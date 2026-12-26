"""Contract reconciliation. Source allocations take precedence over raw attribution."""

from collections import Counter, defaultdict
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connections, transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .finance_settlement import SOURCES, TARGETS, rows
from .services.entity_access import authorize_scope_read
from .services.finance_access import can_edit_finance, require_finance_access
from .views_finance import _semantic_code

MEMBERS = {
    "claim": "claim_id",
    "payment": "payment_request_id",
    "invoice": "invoice_id",
    "transaction": "transaction_id",
}


def source_contracts(cur, kind, pk):
    """A source can belong to several contracts even if its own contract is blank."""
    table = SOURCES[kind][0]
    cur.execute(
        f"""
        SELECT DISTINCT k.id, k.code, k.name
        FROM {table} s
        JOIN LATERAL (
          SELECT s.contract_id AS cid
          UNION SELECT COALESCE(c.contract_id,p.contract_id)
            FROM fin.confirmed_links l
            LEFT JOIN fin.claims c ON c.id=l.claim_id AND NOT c.is_deleted
            LEFT JOIN fin.payment_requests p ON p.id=l.payment_request_id AND NOT p.is_deleted
            WHERE l.{kind}_id=s.id
          UNION SELECT part.contract_id FROM fin.transaction_parts part
            WHERE part.transaction_id=s.id AND %s='transaction'
        ) ids ON true
        JOIN ctr.contracts k ON k.id=ids.cid AND k.org_unit_id=s.my_org_unit_id
        WHERE s.id=%s AND NOT s.is_deleted ORDER BY k.code,k.id
    """,
        [kind, pk],
    )
    return rows(cur)


def groups_for(cur, cid, side):
    cur.execute(
        """SELECT g.id::text,g.period,g.amount,g.name,g.revision,g.partner_id,p.name AS partner
        FROM fin.settlement_groups g LEFT JOIN ctr.partners p ON p.id=g.partner_id
        WHERE g.contract_id=%s AND g.kind=%s ORDER BY g.period,g.name,g.id""",
        [cid, "annual" if side == "claim" else "outsource"],
    )
    return rows(cur)


def load_entries(cur, alias, contract, side):
    """Each source contributes allocated slices plus only its unattributed remainder."""
    cid, org = contract["id"], contract["org"]
    table, amount, day, key = TARGETS[side]
    sales = side == "claim"
    cancelled = _semantic_code(
        alias, f"finance.value.{side}_status.cancelled", "cancelled"
    )
    title = (
        """COALESCE((SELECT v.name FROM ops.settings_nodes v
        JOIN ops.settings_nodes parent ON parent.id=v.parent_id
        WHERE parent.field_ref='finance.claim_type' AND v.code=t.claim_type LIMIT 1),t.title,'청구')
        || COALESCE(' '||t.installment::text||'회','')"""
        if sales
        else "COALESCE(t.title,'지급 요청')"
    )
    cur.execute(
        f"""SELECT t.id::text,t.{day} AS day,t.{amount} AS amount,{title} AS title,
        t.partner_id,m.group_id::text AS gid,p.name AS partner
        FROM {table} t LEFT JOIN fin.settlement_members m ON m.{key}=t.id
        LEFT JOIN ctr.partners p ON p.id=t.partner_id
        WHERE t.contract_id=%s AND t.my_org_unit_id=%s AND NOT t.is_deleted
        AND t.status IS DISTINCT FROM %s ORDER BY t.{day},t.id""",
        [cid, org, cancelled],
    )
    targets = rows(cur)
    for t in targets:
        t.update(kind=side, invoices=[], banks=[], assignable=True)
    entries = targets.copy()
    invoice_cancel = _semantic_code(
        alias, "finance.value.invoice_status.cancelled", "cancelled"
    )
    issued = _semantic_code(alias, "finance.value.invoice_status.issued", "issued")
    for kind, (src, value, direction, date) in SOURCES.items():
        invoice = kind == "invoice"
        code = (
            ("sales" if sales else "purchase")
            if invoice
            else ("in" if sales else "out")
        )
        direction_value = _semantic_code(
            alias, f"finance.value.{direction}.{code}", code
        )
        part = (
            ""
            if invoice
            else """LEFT JOIN LATERAL (
            SELECT COUNT(*) AS n,SUM(amount) FILTER(WHERE contract_id=%s) AS assigned
            FROM fin.transaction_parts WHERE transaction_id=s.id) part ON true"""
        )
        base = "CASE WHEN s.contract_id=%s THEN s." + value + " ELSE 0 END"
        if not invoice:
            base = f"CASE WHEN part.n>0 THEN COALESCE(part.assigned,0) WHEN s.office_common THEN 0 ELSE {base} END"
        extra = (
            """AND s.status IS DISTINCT FROM %s AND (s.issued_date IS NOT NULL
            OR NULLIF(s.approval_no,'') IS NOT NULL OR s.status=%s)"""
            if invoice
            else ""
        )
        label = "s.source_item_name" if invoice else "s.description"
        cur.execute(
            f"""
          WITH links AS (
            SELECT l.{kind}_id AS src_id,l.{key} AS tid,l.amount,
                   SUM(l.amount) OVER(PARTITION BY l.{kind}_id) AS allocated
            FROM fin.confirmed_links l WHERE l.{kind}_id IS NOT NULL
          ), sources AS (
            SELECT s.id,s.{date} AS day,s.{value} AS original,{base} AS attributed,
              COALESCE(NULLIF({label},''),s.source_partner_name,p.name,'—') AS title,
              s.partner_id,p.name AS partner,m.group_id::text AS gid,
              COALESCE(d.direct,0) AS direct,d.n AS matches,
              {"false" if invoice else "part.n>0"} AS split
            FROM {src} s LEFT JOIN ctr.partners p ON p.id=s.partner_id
            LEFT JOIN fin.settlement_members m ON m.{kind}_id=s.id
            LEFT JOIN (SELECT {kind}_id,SUM(amount) AS direct,COUNT(*) AS n
                       FROM fin.invoice_bank_links GROUP BY {kind}_id) d ON d.{kind}_id=s.id
            {part}
            WHERE NOT s.is_deleted AND s.my_org_unit_id=%s AND s.{direction}=%s {extra}
          )
          SELECT s.*,l.tid::text AS target,l.amount,l.allocated
          FROM sources s JOIN links l ON l.src_id=s.id JOIN {table} t ON t.id=l.tid
          WHERE t.contract_id=%s AND t.my_org_unit_id=%s AND NOT t.is_deleted AND t.status IS DISTINCT FROM %s
          UNION ALL
          SELECT s.*,NULL,s.attributed-COALESCE(a.used,0),COALESCE(a.used,0)
          FROM sources s LEFT JOIN (SELECT src_id,MAX(allocated) AS used FROM links GROUP BY src_id) a ON a.src_id=s.id
          WHERE s.attributed<>0 AND s.attributed<>COALESCE(a.used,0) AND (s.attributed>COALESCE(a.used,0) OR s.attributed<0)
        """,
            [cid]
            + ([] if invoice else [cid])
            + [org, direction_value]
            + ([invoice_cancel, issued] if invoice else [])
            + [cid, org, cancelled],
        )
        lookup = {t["id"]: t for t in targets}
        for item in rows(cur):
            item.update(
                id=str(item["id"]),
                kind=kind,
                assignable=not item["target"] and not item["split"],
            )
            if item["target"]:
                lookup[item["target"]]["invoices" if invoice else "banks"].append(item)
            else:
                entries.append(item)
    return entries


def record_url(item):
    kind = item["kind"]
    if kind == "claim":
        return reverse("tenant:finance_claim_detail", args=[item["id"]])
    if kind == "payment":
        return reverse("tenant:finance_payments") + "?org=all&id=" + item["id"]
    page = "tenant:finance_invoices" if kind == "invoice" else "tenant:finance_ledger"
    return reverse(page) + "?settle_source=" + item["id"]


def summarize(entries, limit, sales, focus=""):
    review, lines = [], []
    cash, invoices, billed = [], [], []
    seen = Counter()
    duplicates = set()
    fingerprints = set()

    def flag(reason, item=None):
        review.append(dict(reason=reason, item=item))

    for item in entries:
        item["url"] = record_url(item)
        if item["kind"] in SOURCES:
            (invoices if item["kind"] == "invoice" else cash).append(item)
            if item["direct"] < item["original"]:
                flag(
                    (
                        ("계산서 미입금" if sales else "계산서 미지급")
                        if item["kind"] == "invoice"
                        else "계산서 미연결 또는 부분 연결"
                    ),
                    item,
                )
            if item["kind"] == "transaction" and (
                billed or any(e["kind"] not in SOURCES for e in entries)
            ):
                flag("청구 미배분" if sales else "지급 미배분", item)
            continue
        billed.append(item)
        cash.extend(item["banks"])
        invoices.extend(item["invoices"])
        for s in item["invoices"] + item["banks"]:
            s["url"] = record_url(s)
        inv = sum(i["amount"] for i in item["invoices"])
        paid = sum(i["amount"] for i in item["banks"])
        rest = max(item["amount"] - paid, 0)
        if inv < item["amount"]:
            flag(
                (
                    "계산서 미발행 또는 일부 발행"
                    if sales
                    else "계산서 미수취 또는 일부 수취"
                ),
                item,
            )
        if paid > item["amount"] or inv > item["amount"]:
            flag("청구·요청 금액 초과 배분", item)
        if paid > inv:
            flag("입출금 대비 계산서 부족", item)
        if inv > paid:
            flag("발행 후 미입금" if sales else "수취 후 미지급", item)
        status = (
            "초과 확인"
            if max(inv, paid) > item["amount"]
            else (
                ("미발행" if sales else "미수취")
                if inv < item["amount"]
                else (
                    "완료"
                    if not rest
                    else ("부분 입금" if sales else "부분 지급") if paid else "대기"
                )
            )
        )
        lines.append(
            dict(
                item=item,
                inv=inv,
                paid=paid,
                rest=rest,
                status=status,
                opened=any(
                    focus == s["id"] for s in [item] + item["invoices"] + item["banks"]
                ),
            )
        )
    for s in cash + invoices:
        seen[(s["kind"], s["id"])] += s["amount"]
    for s in {(x["kind"], x["id"]): x for x in cash + invoices}.values():
        fingerprint = (
            s["kind"],
            s["day"],
            s["partner_id"] or s["title"],
            s["original"],
        )
        if fingerprint in fingerprints and fingerprint not in duplicates:
            flag("같은 날짜·거래처·금액의 중복 내역 확인", s)
            duplicates.add(fingerprint)
        fingerprints.add(fingerprint)
        if (
            max(seen[s["kind"], s["id"]], s["allocated"], s["direct"])
            > s["original"]
            > 0
        ):
            flag("중복 배분 의심", s)
    billed_total = sum(t["amount"] for t in billed)
    received = sum(s["amount"] for s in cash)
    if limit is not None and billed_total > limit:
        flag("계약금액 초과 청구" if sales else "외주 계약금액 초과 요청")
    if limit is not None and received > limit:
        flag("계약금액 초과 입출금")
    rest = sum(line["rest"] for line in lines)
    ratio = max(0, min(100, round(received * 100 / limit, 1))) if limit else 0
    return dict(
        lines=lines,
        review=review,
        limit=limit,
        billed=billed_total,
        received=received,
        unpaid=rest,
        ratio=ratio,
        bar=min(100 - ratio, max(0, round(rest * 100 / limit, 1))) if limit else 0,
        remaining=max(limit - received, 0) if limit is not None else None,
        unbilled=max(limit - billed_total, 0) if limit is not None else None,
        unassigned=sum(s["amount"] for s in cash if not s["target"]),
        bills=len(billed),
        banks=len({s["id"] for s in cash}),
        invoices=len({s["id"] for s in invoices}),
        invoiced=sum(s["amount"] for s in invoices),
        extra=[s for s in entries if s["kind"] in SOURCES],
    )


def save_group(cur, contract, sales, groups, entries, post):
    cid = contract["id"]
    gid = post.get("group", "")
    existing = next((g for g in groups if g["id"] == gid), None)
    if gid and (not existing or str(existing["revision"]) != post.get("revision")):
        raise ValueError
    if post.get("action") == "remove" and existing:
        cur.execute(
            "DELETE FROM fin.settlement_groups WHERE id=%s AND contract_id=%s",
            [gid, cid],
        )
        return ""
    name = post.get("name", "").strip()
    period = int(post["period"])
    amount = int(post["amount"])
    partner = None if sales else UUID(post["partner"])
    if (
        not name
        or len(name) > 150
        or not 1900 <= period <= 9999
        or not 0 < amount < 10**18
    ):
        raise ValueError
    if partner:
        cur.execute(
            "SELECT id FROM ctr.partners WHERE id=%s AND COALESCE(status,'') NOT IN ('inactive','deleted')",
            [partner],
        )
        if not cur.fetchone():
            raise ValueError
    available = {
        e["kind"] + ":" + e["id"]: e
        for e in entries
        if e["assignable"] and e["gid"] in (None, gid)
    }
    chosen = set(post.getlist("member"))
    if not chosen <= available.keys():
        raise ValueError
    if (
        sales
        and contract["amount"] is not None
        and sum(g["amount"] for g in groups if g["id"] != gid) + amount
        > contract["amount"]
    ):
        raise ValueError
    if existing:
        cur.execute(
            """UPDATE fin.settlement_groups SET name=%s,period=%s,amount=%s,partner_id=%s,
                       revision=revision+1 WHERE id=%s AND contract_id=%s""",
            [name, period, amount, partner, gid, cid],
        )
        cur.execute("DELETE FROM fin.settlement_members WHERE group_id=%s", [gid])
    else:
        cur.execute(
            """INSERT INTO fin.settlement_groups(contract_id,kind,name,period,amount,partner_id)
                       VALUES(%s,%s,%s,%s,%s,%s) RETURNING id::text""",
            [cid, "annual" if sales else "outsource", name, period, amount, partner],
        )
        gid = cur.fetchone()[0]
    for token in sorted(chosen):
        entry = available[token]
        if partner and entry["partner_id"] and str(entry["partner_id"]) != str(partner):
            raise ValueError
        kind = entry["kind"]
        table = (SOURCES.get(kind) or TARGETS[kind])[0]
        cur.execute(
            f"""SELECT id FROM {table} WHERE id=%s AND contract_id=%s AND my_org_unit_id=%s
                        AND NOT is_deleted AND partner_id IS NOT DISTINCT FROM %s FOR SHARE""",
            [entry["id"], cid, contract["org"], entry["partner_id"]],
        )
        if not cur.fetchone():
            raise ValueError
        # A source can move to a different contract through the existing editor.
        # Retire a stale membership only on an explicit new assignment.
        cur.execute(
            f"""DELETE FROM fin.settlement_members m USING fin.settlement_groups g
                WHERE m.group_id=g.id AND m.{MEMBERS[kind]}=%s
                AND (g.contract_id<>%s OR g.kind<>%s)""",
            [entry["id"], cid, "annual" if sales else "outsource"],
        )
        cur.execute(
            f"INSERT INTO fin.settlement_members(group_id,{MEMBERS[kind]}) VALUES(%s,%s)",
            [gid, entry["id"]],
        )
    return gid


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def contract_settlement(request, contract_id):
    write = request.method == "POST"
    alias = require_finance_access(request, write=write)
    if not authorize_scope_read(request, alias, "contract", contract_id):
        raise PermissionDenied
    side = request.GET.get("side", "claim")
    if side not in TARGETS:
        raise Http404
    sales = side == "claim"
    focus = request.GET.get("focus", "")
    if focus:
        try:
            focus = str(UUID(focus))
        except ValueError:
            raise Http404
    selected = request.GET.get("group")
    editable = can_edit_finance(request)
    partners = []
    try:
        with transaction.atomic(using=alias), connections[alias].cursor() as cur:
            cur.execute(
                """SELECT k.id,k.code,k.name,k.org_unit_id AS org,k.amount,p.name AS client
                FROM ctr.contracts k LEFT JOIN ctr.partners p ON p.id=k.client_id WHERE k.id=%s"""
                + (" FOR UPDATE OF k" if write else ""),
                [contract_id],
            )
            contract = next(iter(rows(cur)), None)
            if not contract:
                raise Http404
            if not contract["org"]:
                return HttpResponseBadRequest("계약의 귀속회사를 먼저 지정하세요.")
            groups = groups_for(cur, contract_id, side)
            entries = load_entries(cur, alias, contract, side)
            group_ids = {g["id"] for g in groups}
            for e in entries:
                if e["gid"] not in group_ids:
                    e["gid"] = None
            if write:
                selected = save_group(
                    cur, contract, sales, groups, entries, request.POST
                )
                groups = groups_for(cur, contract_id, side)
                entries = load_entries(cur, alias, contract, side)
            if editable and not sales and not request.GET.get("mini"):
                cur.execute(
                    "SELECT id,name FROM ctr.partners WHERE COALESCE(status,'') NOT IN ('inactive','deleted') ORDER BY name"
                )
                partners = rows(cur)
    except (ValueError, KeyError, IntegrityError):
        return HttpResponseBadRequest(
            "금액·거래처·중복 여부를 확인하세요. 차수 합계는 총괄액 이하여야 합니다. 변경된 자료는 다시 열어주세요."
        )
    grouped = defaultdict(list)
    valid = {g["id"]: g for g in groups}
    focus_groups = set()
    for e in entries:
        if e["gid"] not in valid:
            e["gid"] = None
        grouped[e["gid"]].append(e)
        if any(
            x["id"] == focus for x in [e] + e.get("banks", []) + e.get("invoices", [])
        ):
            focus_groups.add(e["gid"])
    if selected is None and len(focus_groups) == 1 and not sales:
        selected = next(iter(focus_groups))
    group = valid.get(selected)
    data = grouped[selected] if group else entries
    limit = group["amount"] if group else contract["amount"] if sales else None
    report = summarize(data, limit, sales, focus)
    for g in groups:
        g["summary"] = summarize(grouped[g["id"]], g["amount"], sales, focus)
        g["focused"] = g["id"] in focus_groups
        if not group and (
            g["summary"]["billed"] > g["amount"]
            or g["summary"]["received"] > g["amount"]
        ):
            report["review"].append(dict(reason=g["name"] + " · 계약금액 초과 확인"))
    if (
        sales
        and not group
        and limit is not None
        and sum(g["amount"] for g in groups) > limit
    ):
        report["review"].append(dict(reason="차수 합계가 총괄 계약액을 초과합니다."))
    if groups and not group and grouped[None]:
        report["review"].append(dict(reason="차수·외주 미지정 내역 확인"))
    if not sales:
        for e in data:
            owner = valid.get(e["gid"])
            if (
                owner
                and e["partner_id"]
                and str(owner["partner_id"]) != str(e["partner_id"])
            ):
                report["review"].append(dict(reason="외주 거래처 변경 확인", item=e))
    return render(
        request,
        "geoflow_ops/finance/_contract_settlement.html",
        dict(
            c=contract,
            groups=groups,
            group=group,
            sales=sales,
            side=side,
            report=report,
            partners=partners,
            editable=editable,
            focus=focus,
            mini=request.GET.get("mini") == "1",
            choices=[
                e
                for e in entries
                if e["assignable"] and (not e["gid"] or e["gid"] == selected)
            ],
        ),
    )
