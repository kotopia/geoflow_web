"""Review Clobe exports against the tenant ledger. No remote write is implied."""

import json
from collections import defaultdict
from copy import copy
from datetime import date, timedelta
from io import BytesIO
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connections, transaction, IntegrityError, DataError
from django.http import HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .finance_import_views_v2 import _partner_indexes, _partner_match, _actor
from .finance_import_views_v4 import _choices
from .finance_import_views_v5 import _commit_preview
from .finance_pages_v4 import _selected_org
from .finance_settlement import rows, save_direct, source_record
from .services import clobe, clobe_mcp
from .services.finance_access import require_finance_access, can_edit_finance
from .services.ledger_reporting import category_rules
from .views_finance import _semantic_code

SESSION = "finance_clobe_review"


def effective_binding(alias, org):
    config = clobe_mcp.binding(alias, org)
    if config or not org:
        return config
    with connections[alias].cursor() as cur:
        cur.execute("SELECT company_id FROM fin.clobe_sync WHERE org_id=%s", [org])
        row = cur.fetchone()
        if not row:
            return None
        cur.execute(
            """SELECT DISTINCT t.account_id::text, s.account_id
           FROM fin.clobe_bank_snapshot s JOIN fin.transactions t ON t.id=s.transaction_id
           JOIN fin.accounts a ON a.id=t.account_id AND a.my_org_unit_id=t.my_org_unit_id
           WHERE s.org_id=%s AND s.company_id=%s AND t.my_org_unit_id=s.org_id
           AND a.active AND NOT a.is_deleted AND NOT t.is_deleted""",
            [org, row[0]],
        )
        pairs = cur.fetchall()
        accounts = dict(pairs)
        if len(accounts) != len(pairs) or len(set(accounts.values())) != len(pairs):
            accounts = {}
        return dict(company=row[0], accounts=accounts)


def codes(alias):
    return {
        x: _semantic_code(alias, "finance.value." + field + "." + x, x)
        for field, values in (
            ("invoice_type", ("sales", "purchase")),
            ("transaction_type", ("in", "out")),
            ("invoice_status", ("issued", "cancelled")),
        )
        for x in values
    }


def accounts_for(cur, org):
    cur.execute(
        """SELECT id::text,account_number FROM fin.accounts
        WHERE my_org_unit_id=%s AND active AND NOT is_deleted""",
        [org],
    )
    result = defaultdict(list)
    for uid, number in cur.fetchall():
        if number and len(clobe.digits(number)) >= 7:
            result[clobe.digits(number)].append(uid)
    return result


def inspect_records(cur, org, items, types):
    """Fingerprint avoids repeats. Other possible duplicates require explicit reconciliation."""
    if not items:
        return []
    days = [date.fromisoformat(x["day"]) for x in items]
    lower = min(days)
    upper = max(days)
    prior = []
    by_fp = defaultdict(list)
    by_day = defaultdict(list)
    for bank in (False, True):
        table, day, direction, amount, extra = (
            (
                "transactions",
                "transaction_date",
                "transaction_type",
                "amount",
                "account_id::text,NULL,false",
            )
            if bank
            else (
                "tax_invoices",
                "written_date",
                "invoice_type",
                "total_amount",
                "NULL,source_item_name,status IS NOT DISTINCT FROM %s",
            )
        )
        cur.execute(
            f"""SELECT id::text,import_fingerprint,{day},{direction},{amount},is_deleted,{extra}
          FROM fin.{table} WHERE my_org_unit_id=%s AND ({day} BETWEEN %s AND %s OR import_fingerprint=ANY(%s))""",
            ([] if bank else [types["cancelled"]])
            + [
                org,
                lower if bank else lower - timedelta(days=366),
                upper,
                [x["payload"]["fingerprint"] for x in items if x["bank"] == bank],
            ],
        )
        for (
            uid,
            fp,
            dt,
            direct,
            value,
            deleted,
            aid,
            title,
            cancelled,
        ) in cur.fetchall():
            if fp:
                by_fp[fp].append(
                    (uid, deleted or cancelled, str(dt), direct, value, aid)
                )
            by_day[bank, str(dt), direct, value].append((uid, aid, deleted))
            if (
                not bank
                and not deleted
                and not cancelled
                and title
                and direct in (types["sales"], types["purchase"])
            ):
                prior.append(
                    dict(
                        existing=uid,
                        text=title,
                        day=str(dt),
                        amount=int(value),
                        incoming=direct == types["sales"],
                    )
                )
    for x in items:
        bank = x["bank"]
        p = x["payload"]
        direction = types[
            (
                ("in" if x["incoming"] else "out")
                if bank
                else ("sales" if x["incoming"] else "purchase")
            )
        ]
        p["transaction_type" if bank else "invoice_type"] = direction
        if not bank:
            p["status"] = types["issued"]
        found = by_fp[p["fingerprint"]]
        if found:
            uid, deleted, dt, direct, value, aid = found[0]
            if (
                len(found) != 1
                or deleted
                or (dt, direct, value, aid)
                != (x["day"], direction, x["amount"], p.get("account_id"))
            ):
                x["warning"] = "기존 변경·삭제 자료 확인"
            else:
                x["existing"] = uid
        elif any(
            not bank or not aid or aid == p["account_id"]
            for _, aid, _ in by_day[bank, x["day"], direction, x["amount"]]
        ):
            x["warning"] = "기존 동액 내역 확인"
        x["selectable"] = not x["warning"] and (bank or not x.get("existing"))
    return prior


def preview(alias, org, biz, files, types, contracts):
    invoices, banks = [], []
    if not files:
        raise ValueError("엑셀을 첨부하세요.")
    with connections[alias].cursor() as cur:
        accounts = accounts_for(cur, org)
        if files.get("invoice"):
            invoices = clobe.parse(files["invoice"], False, org, biz, accounts)
        if files.get("bank"):
            banks = clobe.parse(files["bank"], True, org, biz, accounts)
        items = invoices + banks
        if not items:
            raise ValueError("가져올 내용이 없습니다.")
        prior = inspect_records(cur, org, items, types)
    clobe.match_proofs(invoices, banks, prior)
    clobe.suggest_invoices(invoices, banks)
    partners = _partner_indexes(alias)
    for x in items:
        p = x["payload"]
        p["partner_id"] = (
            _partner_match(
                *partners,
                x.get("party") or p["source_partner_name"],
                p.get("source_partner_biz_no", ""),
            )
            or ""
        )
        x["shortlist"] = (
            [c["id"] for c in clobe.recommend(x, contracts)]
            if x["selectable"] and not x.get("existing")
            else []
        )
    return dict(
        biz_key=clobe.key(org, biz),
        org=org,
        alias=alias,
        token=uuid4().hex,
        items=items,
        invoices=len(invoices),
        banks=len(banks),
        matched=sum(x.get("proof_state") == "일치 후보" for x in banks),
        held=sum(bool(x["warning"]) for x in items),
    )


def commit(request, alias, org, contracts, types):
    review = request.session.get(SESSION) or {}
    if (alias, org, request.POST.get("token")) != (
        review.get("alias"),
        review.get("org"),
        review.get("token"),
    ) or not review:
        raise ValueError("회사 또는 미리보기가 바뀌었습니다. 다시 첨부하세요.")
    selected = set(request.POST.getlist("pick"))
    pairs = set(request.POST.getlist("pair"))
    items = review["items"]
    idx = {x["index"]: x for x in items}
    if (
        len(selected) > 200
        or not selected
        or not selected <= {x["index"] for x in items if x["selectable"]}
        or not pairs <= selected
    ):
        raise ValueError("저장할 행과 연결할 통장 행을 선택하세요.")
    clean = copy(request)
    clean.POST = QueryDict("", mutable=True)
    ids = {c["id"] for c in contracts}
    total = observed = 0
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute("SELECT id FROM ops.my_org_units WHERE id=%s FOR UPDATE", [org])
        if not cur.fetchone():
            raise ValueError("회사 확인이 필요합니다.")
        accounts = accounts_for(cur, org)
        chosen = [
            dict(idx[k], payload=dict(idx[k]["payload"])) for k in sorted(selected)
        ]
        for item in chosen:
            item.pop("existing", None)
        inspect_records(cur, org, chosen, types)
        for x in chosen:
            k = x["index"]
            if x["warning"] or x.get("existing") != idx[k].get("existing"):
                raise ValueError(
                    "이미 저장되었거나 중복 가능성이 있습니다. 다시 미리보기 하세요."
                )
            if x["bank"] and not any(
                a == [x["payload"]["account_id"]]
                and clobe.key(org, n) == x["account_key"]
                for n, a in accounts.items()
            ):
                raise ValueError("등록 계좌를 다시 확인하세요.")
            if x.get("existing"):
                continue
            cid = request.POST.get("contract_" + k, "")
            if cid and cid not in ids and not (x["bank"] and cid == "office"):
                raise ValueError("같은 회사의 계약만 선택하세요.")
            clean.POST["row_contract_" + k] = cid
            if x["bank"]:
                clean.POST["row_category_" + k] = request.POST.get("category_" + k, "")
        for bank, table in [(False, "tax_invoices"), (True, "transactions")]:
            new = [x for x in chosen if x["bank"] == bank and not x.get("existing")]
            if not new:
                continue
            batch = dict(
                import_type="transaction" if bank else "invoice",
                global_org_id=org,
                rows=new,
            )
            created, errors, batch_id, _ = _commit_preview(
                alias, batch, selected, clean
            )
            if errors or created != len(new):
                raise ValueError("거래처·계약·계정 설정을 확인하세요.")
            cur.execute(
                f"""SELECT import_fingerprint,id::text FROM fin.{table}
                WHERE my_org_unit_id=%s AND import_batch_id=%s""",
                [org, batch_id],
            )
            saved = dict(cur.fetchall())
            for x in new:
                x["existing"] = saved[x["payload"]["fingerprint"]]
            total += created
        current = {x["index"]: x for x in chosen}
        for x in chosen:
            if not x["bank"]:
                continue
            cur.execute(
                """INSERT INTO fin.clobe_observations(org_id,transaction_id,actor,source_at,traded_at,
                bank_label,group_label,party_label,evidence,source_memo) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (org_id,transaction_id,source_at) DO UPDATE SET source_memo=excluded.source_memo
                WHERE fin.clobe_observations.source_memo IS NULL""",
                [
                    org,
                    x["existing"],
                    _actor(request),
                    x["stamp"],
                    x["moment"],
                    x["label"],
                    x["group"],
                    x["party"],
                    x["proof"],
                    x.get("source_memo"),
                ],
            )
            observed += cur.rowcount
        for k in sorted(pairs):
            x = current[k]
            iid = x.get("match_id") or current.get(x.get("match"), {}).get("existing")
            if x.get("proof_state") != "일치 후보" or not iid:
                raise ValueError("연결할 계산서도 함께 선택하세요.")
            tid = x["existing"]
            inv = source_record(cur, "invoice", iid, True)
            tx = source_record(cur, "transaction", tid, True)
            cur.execute(
                "SELECT 1 FROM fin.invoice_bank_links WHERE invoice_id=%s OR transaction_id=%s UNION ALL SELECT 1 FROM fin.confirmed_links WHERE invoice_id=%s OR transaction_id=%s",
                [iid, tid, iid, tid],
            )
            if (
                cur.fetchone()
                or str(inv["my_org_unit_id"]) != org
                or inv["amount"] != tx["amount"]
                or inv["amount"] != x["amount"]
                or clobe.proof(inv["date"], inv["source_item_name"]) != x["proof"]
                or tx["split"]
                or tx["office_common"]
            ):
                raise ValueError("기존 연결·분할·변경 내역은 상세에서 직접 검토하세요.")
            save_direct(
                cur,
                alias,
                "invoice",
                iid,
                dict(
                    candidate="direct:" + tid,
                    version=inv["updated_at"].isoformat(),
                    other_version=tx["updated_at"].isoformat(),
                    amount=str(x["amount"]),
                ),
            )
    request.session.pop(SESSION, None)
    messages.success(
        request,
        f"신규 {total}건 · 대조 이력 {observed}건 · 직접 연결 {len(pairs)}건 저장",
    )


def ledger(cur, org, start, end, types, categories):
    cur.execute(
        """SELECT t.id::text,t.transaction_date AS day,t.transaction_type AS direction,t.amount,
        t.description,t.category_code,t.office_common,k.code,k.name AS title,p.name AS partner,
        COALESCE(NULLIF(a.display_alias,''),a.account_name) AS account,
        o.source_at,o.traded_at,o.bank_label,o.party_label,o.group_label,o.evidence,
        CASE WHEN m.read_at IS NOT NULL AND (o.source_at IS NULL OR m.read_at >= o.source_at AT TIME ZONE 'Asia/Seoul')
          THEN m.source_memo ELSE o.source_memo END AS source_memo,
        m.read_at,m.is_unclassified,
        ARRAY(SELECT CASE WHEN s.office THEN 'COMMON' ELSE sc.code END FROM fin.transaction_parts s
           LEFT JOIN ctr.contracts sc ON sc.id=s.contract_id AND sc.org_unit_id=t.my_org_unit_id
           WHERE s.transaction_id=t.id ORDER BY s.line) AS parts
        FROM fin.transactions t LEFT JOIN ctr.contracts k ON k.id=t.contract_id AND k.org_unit_id=t.my_org_unit_id
        LEFT JOIN ctr.partners p ON p.id=t.partner_id
        LEFT JOIN fin.accounts a ON a.id=t.account_id AND a.my_org_unit_id=t.my_org_unit_id
        LEFT JOIN fin.clobe_bank_snapshot m ON m.transaction_id=t.id AND m.org_id=t.my_org_unit_id
        LEFT JOIN LATERAL (SELECT * FROM fin.clobe_observations
           WHERE transaction_id=t.id AND org_id=t.my_org_unit_id ORDER BY source_at DESC LIMIT 1) o ON true
        WHERE t.my_org_unit_id=%s AND NOT t.is_deleted AND t.transaction_date BETWEEN %s AND %s
        ORDER BY t.transaction_date DESC,t.id LIMIT 3001""",
        [org, start, end],
    )
    result = rows(cur)
    if len(result) > 3000:
        raise ValueError("3,000건 이내로 기간을 줄여 주세요.")
    cur.execute(
        """SELECT b.transaction_id::text,i.written_date,i.source_item_name,b.amount,i.total_amount,
             i.status,i.invoice_type FROM fin.invoice_bank_links b
             JOIN fin.tax_invoices i ON i.id=b.invoice_id WHERE i.my_org_unit_id=%s AND NOT i.is_deleted
             AND b.transaction_id=ANY(%s::uuid[]) ORDER BY i.written_date,i.id""",
        [org, [x["id"] for x in result]],
    )
    links = defaultdict(list)
    for tid, day, title, value, total, status, kind in cur.fetchall():
        links[tid].append((clobe.proof(day, title or ""), value, total, status, kind))
    mapping = {c["code"]: c for c in categories}
    for x in result:
        x["split"] = bool(x.get("parts"))
        clobe.plan_memo(x)
        cat = mapping.get(x["category_code"], {})
        x["category"] = cat.get("name", "")
        x["label"] = cat.get("mapped", "")
        x["group"] = (
            "사무실 공통"
            if x["office_common"]
            else " · ".join(filter(None, [x["code"], x["title"]]))
        )
        incoming = x["direction"] == types["in"]
        x["flow"] = "입금" if incoming else "출금"
        items = links[x["id"]]
        x["proofs"] = " / ".join(f"{desc} ({amount:,}원)" for desc, amount, *_ in items)
        x["state"] = "등록 대기"
        if x["split"] or x["direction"] not in (types["in"], types["out"]):
            x["state"] = "분할·방향 검토"
        elif not x["label"]:
            x["state"] = "계정 지정 필요"
        elif not x["group"]:
            x["state"] = "귀속 지정 필요"
        elif any(
            status == types["cancelled"]
            or kind != types["sales" if incoming else "purchase"]
            for _, _, _, status, kind in items
        ):
            x["state"] = "증빙 검토"
        elif x["source_at"]:
            same = (
                x["label"] == x["bank_label"]
                and x["memo_state"] == "일치"
                and x.get("is_unclassified") is not True
                and (not x["partner"] or x["party_label"] == x["partner"])
            )
            if items or x["evidence"]:
                if (
                    len(items) != 1
                    or items[0][0] != x["evidence"]
                    or items[0][1] != items[0][2]
                    or items[0][1] != x["amount"]
                ):
                    x["state"] = "정산 검토"
                elif same:
                    x["state"] = "표기 일치"
            elif same:
                x["state"] = "표기 일치"
    return result


def workbook(records, categories, company):
    book = Workbook()
    sheet = book.active
    sheet.title = "등록 검토"
    sheet.append(
        [
            "회사",
            "거래일",
            "계좌 별칭",
            "방향",
            "금액",
            "적요",
            "계정",
            "계약·귀속",
            "거래처",
            "직접 연결 및 배분액",
            "상태",
            "원본 계정",
            "원본 그룹",
            "원본 거래처",
            "원본 증빙",
            "대조 파일 기준일",
            "계약코드",
            "클로브 원문",
            "메모 제안",
            "메모 상태",
        ]
    )
    for r in records:
        sheet.append(
            [company]
            + [
                r[k]
                for k in "day account flow amount description label group partner proofs state bank_label group_label party_label evidence source_at contract_codes source_memo proposed memo_state".split()
            ]
        )
    labels = book.create_sheet("계정 연결")
    labels.append(["회사", "대분류", "세부분류", "클로브 계정"])
    for c in categories:
        labels.append([company, c["group"], c["name"], c["mapped"]])
    for ws in book:
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                if cell.row == 1:
                    cell.font = Font(color="FFFFFF", bold=True)
                    cell.fill = PatternFill("solid", fgColor="31599D")
                    ws.column_dimensions[cell.column_letter].width = (
                        40 if cell.column in (6, 8, 10, 15) else 22
                    )
    output = BytesIO()
    book.save(output)
    return HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="geoflow-clobe-review.xlsx"'
        },
    )


def map_labels(alias, org, categories, post):
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        for c in sorted(categories, key=lambda c: c["id"]):
            name = "label_" + c["id"]
            if name not in post:
                continue
            value = post[name].strip()
            if len(value) > 150:
                raise ValueError("계정명은 150자까지 가능합니다.")
            if value == c["mapped"]:
                continue
            if value:
                cur.execute(
                    """INSERT INTO fin.clobe_labels(org_id,category_id,label) VALUES(%s,%s,%s)
                   ON CONFLICT(org_id,category_id) DO UPDATE SET label=excluded.label""",
                    [org, c["id"], value],
                )
            else:
                cur.execute(
                    "DELETE FROM fin.clobe_labels WHERE org_id=%s AND category_id=%s",
                    [org, c["id"]],
                )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def clobe_finance(request):
    write = request.method == "POST"
    alias = require_finance_access(request, write=write)
    units, contracts, _, _ = _choices(alias)
    org = _selected_org(request, units)
    company = next((u for u in units if u["id"] == org), None)
    contracts = [c for c in contracts if c["org_unit_id"] == org]
    ctx = dict(
        finance_section="clobe",
        org=org,
        company=company,
        editable=can_edit_finance(request),
        tab=request.GET.get("tab", "send"),
        groups=clobe.ACCOUNT_GROUPS,
    )
    template = "geoflow_ops/finance/clobe.html"
    if not org:
        return render(request, template, ctx)
    biz = clobe.digits(company["biz_no"])
    config = effective_binding(alias, org)
    if ctx["editable"]:
        with connections[alias].cursor() as cur:
            cur.execute(
                "SELECT checked_at,report::text FROM fin.clobe_sync WHERE org_id=%s",
                [org],
            )
            last = cur.fetchone()
            if last:
                ctx.update(
                    sync_at=last[0],
                    sync_stamp=last[0].isoformat(),
                    sync=json.loads(last[1]),
                )
        ctx["setup"] = clobe_mcp.readiness(config)
    types = codes(alias)
    categories = [c for c in category_rules(alias) if c["active"]]
    with connections[alias].cursor() as cur:
        cur.execute(
            "SELECT category_id::text,label FROM fin.clobe_labels WHERE org_id=%s",
            [org],
        )
        mapping = dict(cur.fetchall())
    for c in categories:
        c["mapped"] = mapping.get(c["id"], "")
    ctx["categories"] = categories
    try:
        if write:
            if org != request.POST.get("org"):
                raise ValueError("귀속회사가 변경되었습니다.")
            action = request.POST.get("action")
            if action == "retry" and ctx["editable"]:
                from .services.clobe_recovery import retry_one

                try:
                    retry_one(
                        alias,
                        org,
                        biz,
                        request.POST.get("ticket"),
                        request.POST.get("stamp"),
                    )
                except (
                    clobe_mcp.Unavailable,
                    OSError,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    raise ValueError(
                        "재처리를 보류했습니다. 계좌와 클로브 원본 연결 상태를 확인하세요."
                    ) from None
                messages.success(
                    request,
                    "선택한 원본을 재처리했습니다. 전체 집계는 다음 자동 수집 시 갱신됩니다.",
                )
                return redirect(request.path + "?tab=map&org=" + org)
            if action == "map":
                map_labels(alias, org, categories, request.POST)
                messages.success(request, "회사별 계정 연결을 저장했습니다.")
                return redirect(request.path + "?tab=map&org=" + org)
            if action == "preview":
                request.session[SESSION] = preview(
                    alias, org, biz, request.FILES, types, contracts
                )
                return redirect(request.path + "?tab=import&org=" + org)
            if action != "commit" or request.session.get(SESSION, {}).get(
                "biz_key"
            ) != clobe.key(org, biz):
                raise ValueError("회사와 미리보기를 다시 확인하세요.")
            commit(request, alias, org, contracts, types)
            return redirect(request.path + "?org=" + org)
        if ctx["tab"] == "import" and ctx["editable"]:
            review = request.session.get(SESSION, {})
            if review.get("org") == org and review.get("alias") == alias:
                ctx["review"] = review
                ctx["contracts"] = [
                    dict(id=c["id"], name=(c["code"] + " " + c["name"]).strip())
                    for c in contracts
                ]
        elif ctx["tab"] != "map":
            end = timezone.localdate()
            ctx.update(
                start=request.GET.get("start") or str(end - timedelta(days=60)),
                end=request.GET.get("end") or str(end),
            )
            try:
                first, last = map(date.fromisoformat, [ctx["start"], ctx["end"]])
                if first > last:
                    raise ValueError
            except ValueError:
                raise ValueError("조회 기간을 확인하세요.") from None
            with connections[alias].cursor() as cur:
                records = ledger(cur, org, first, last, types, categories)
            query = request.GET.get("contract", "").strip()[:100]
            ctx["contract_filter"] = query
            if query:
                records = [
                    r
                    for r in records
                    if any(
                        query.casefold() in v.casefold()
                        for v in (r["contract_codes"], r["original_codes"], r["group"])
                    )
                ]
            if request.GET.get("download") == "1":
                return workbook(records, categories, company["name"])
            ctx["mcp_enabled"] = bool(
                config and config["accounts"] and ctx["editable"] and not ctx["setup"]
            )
            check = request.session.pop("clobe_check", [])
            if check[:2] == [alias, org]:
                ctx.update(checked_id=check[2], notice=check[3])
            ctx["records"] = records
    except (IntegrityError, DataError):
        ctx["problem"] = (
            "중복 또는 입력 범위 오류로 저장을 취소했습니다. 원본을 다시 확인하세요."
        )
    except ValueError as exc:
        ctx["problem"] = (
            str(exc)
            if isinstance(exc.args[0] if exc.args else None, str)
            and str(exc)[:1]
            and "가" <= str(exc)[0] <= "힣"
            else "입력값을 확인하세요."
        )
    return render(request, template, ctx)


def check_sample(alias, org, config, biz, types):
    """Latest previously imported Clobe row from this company and a configured account."""
    if not config["accounts"]:
        return None
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT t.account_id::text,t.transaction_date,t.transaction_type,t.amount,t.import_fingerprint
            FROM fin.transactions t JOIN fin.accounts a ON a.id=t.account_id AND a.my_org_unit_id=t.my_org_unit_id
            WHERE t.my_org_unit_id=%s AND t.account_id::text=ANY(%s) AND a.active AND NOT a.is_deleted
            AND NOT t.is_deleted AND t.import_fingerprint IS NOT NULL AND (t.source_type='clobe' OR EXISTS(
            SELECT 1 FROM fin.clobe_observations o WHERE o.org_id=t.my_org_unit_id AND o.transaction_id=t.id))
            ORDER BY t.transaction_date DESC,t.id LIMIT 1""",
            [org, list(config["accounts"])],
        )
        row = cur.fetchone()
    if not row or row[2] not in (types["in"], types["out"]):
        return None
    aid, day, direction, value, fp = row
    return dict(
        org=org,
        biz=biz,
        aid=aid,
        day=day,
        fp=fp,
        amounts=(int(value), 0) if direction == types["in"] else (0, int(value)),
    )


@login_required
@never_cache
@require_http_methods(["POST"])
def check_clobe(request, record_id):
    alias = require_finance_access(request, write=True)
    org = _selected_org(request, _choices(alias)[0])
    config = effective_binding(alias, org)
    if not org or request.POST.get("org") != org or not config:
        return HttpResponse("회사별 클로브 연결을 확인하세요.", status=403)
    types = codes(alias)
    try:
        with connections[alias].cursor() as cur:
            cur.execute(
                """SELECT t.transaction_date AS day,t.account_id::text AS aid,t.import_fingerprint AS fp,
                t.transaction_type AS direction,t.amount,u.biz_no AS biz,t.updated_at
                FROM fin.transactions t JOIN ops.my_org_units u ON t.my_org_unit_id=u.id
                JOIN fin.accounts a ON a.id=t.account_id AND a.my_org_unit_id=u.id
                WHERE t.id=%s AND u.id=%s AND NOT t.is_deleted AND a.active AND NOT a.is_deleted""",
                [record_id, org],
            )
            source = rows(cur)[0]
            incoming = source["direction"] == types["in"]
            if not incoming and source["direction"] != types["out"]:
                raise clobe_mcp.Unavailable
            value = int(source["amount"])
            source.update(org=org, amounts=(value, 0) if incoming else (0, value))
            cur.execute(
                """SELECT i.written_date AS day,i.approval_no AS approval,b.amount,i.total_amount,i.status,i.invoice_type
                FROM fin.invoice_bank_links b JOIN fin.tax_invoices i ON b.invoice_id=i.id
                WHERE b.transaction_id=%s AND i.my_org_unit_id=%s AND NOT i.is_deleted""",
                [record_id, org],
            )
            links = rows(cur)
        notice = "메모 조회 완료 · 정산 미리보기 대상 없음"
        with clobe_mcp.session() as query:
            hit = clobe_mcp.bank_match(query, config, source)
            if links:
                notice = "메모 조회 완료 · 정산은 별도 확인 필요"
                inv = links[0]
                if (
                    len(links) == 1
                    and inv["amount"] == inv["total_amount"] == value
                    and inv["status"] == types["issued"]
                    and inv["invoice_type"]
                    == types["sales" if incoming else "purchase"]
                ):
                    inv["kind"] = "SALES" if incoming else "PURCHASE"
                    try:
                        clobe_mcp.preview_link(query, config["company"], hit, inv)
                        notice = f"클로브 정산 미리보기 · {value:,}원 연결 가능 · 양쪽 예상 잔액 0원 (미등록)"
                    except clobe_mcp.Unavailable:
                        pass
        with transaction.atomic(using=alias), connections[alias].cursor() as cur:
            cur.execute(
                "SELECT 1 FROM fin.transactions WHERE id=%s AND my_org_unit_id=%s AND updated_at=%s AND NOT is_deleted FOR UPDATE",
                [record_id, org, source["updated_at"]],
            )
            if not cur.fetchone():
                raise clobe_mcp.Unavailable
            save_snapshot(cur, org, record_id, config, hit)
    except (
        clobe_mcp.Unavailable,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
        IntegrityError,
        DataError,
    ):
        notice = "대조 보류 · 서버 인증, 계좌 매핑 또는 클로브 거래 원본을 확인하세요."
    params = QueryDict("", mutable=True)
    params.update(
        dict(
            org=org,
            start=request.POST.get("start", ""),
            end=request.POST.get("end", ""),
            contract=request.POST.get("contract", ""),
        )
    )
    request.session["clobe_check"] = [alias, org, str(record_id), notice]
    return redirect(
        reverse("tenant:finance_clobe")
        + "?"
        + params.urlencode()
        + "#bank-"
        + str(record_id)
    )


@login_required
@never_cache
@require_http_methods(["POST"])
def diagnose_clobe(request):
    alias = require_finance_access(request, write=True)
    units = _choices(alias)[0]
    org = _selected_org(request, units)
    if not org or org != request.POST.get("org"):
        return HttpResponse("귀속회사를 다시 확인하세요.", status=403)
    config = effective_binding(alias, org)
    if clobe_mcp.readiness(config):
        return HttpResponse("클로브 연결 설정을 확인하세요.", status=409)
    company = next(u for u in units if u["id"] == org)
    biz = clobe.digits(company["biz_no"])
    sample = check_sample(alias, org, config, biz, codes(alias))
    report = clobe_mcp.diagnose(config, biz, sample)
    return render(
        request,
        "geoflow_ops/finance/_clobe_status.html",
        dict(
            org=org,
            editable=True,
            report=report,
            groups=report["groups"] or clobe.ACCOUNT_GROUPS,
        ),
    )


def save_snapshot(cur, org, record_id, config, hit):
    cur.execute(
        """INSERT INTO fin.clobe_bank_snapshot AS s
        (org_id,transaction_id,company_id,account_id,bank_id,label_id,category_id,is_unclassified,source_memo)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(org_id,transaction_id) DO UPDATE SET source_memo=excluded.source_memo,
        label_id=excluded.label_id,category_id=excluded.category_id,is_unclassified=excluded.is_unclassified,read_at=clock_timestamp()
        WHERE (s.company_id,s.account_id,s.bank_id)=(excluded.company_id,excluded.account_id,excluded.bank_id)""",
        [
            org,
            record_id,
            config["company"],
            hit["accountId"],
            hit["transactionId"],
            hit.get("labelId"),
            hit.get("categoryId"),
            hit.get("isUnclassified"),
            hit.get("memo") or "",
        ],
    )
    if not cur.rowcount:
        raise clobe_mcp.Unavailable
