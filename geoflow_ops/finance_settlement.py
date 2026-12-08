"""Tenant finance source reconciliation and printable document snapshots."""

import json
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.db import connections, transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .services.finance_contracts import BILLING_PARTNER_SQL
from .services.finance_access import can_edit_finance, require_finance_access
from .views_finance import _semantic_code

SOURCES = {
    "invoice": ("fin.tax_invoices", "total_amount", "invoice_type", "written_date"),
    "transaction": (
        "fin.transactions",
        "amount",
        "transaction_type",
        "transaction_date",
    ),
}
TARGETS = {
    "claim": ("fin.claims", "total_amount", "claim_date", "claim_id"),
    "payment": ("fin.payment_requests", "amount", "request_date", "payment_request_id"),
}


def rows(cursor):
    fields = [field[0] for field in cursor.description]
    return [dict(zip(fields, record)) for record in cursor.fetchall()]


def source_record(cur, kind, pk, lock):
    table, amount, direction, date = SOURCES[kind]
    invoice_fields = (
        ",s.approval_no,s.issued_date,s.supply_amount,s.vat_amount,s.attachment_id"
        if kind == "invoice"
        else ",s.description,s.office_common"
    )
    cur.execute(
        f"""SELECT s.id,s.{amount} AS amount,s.{direction} AS direction,s.{date} AS date,
        s.partner_id,s.my_org_unit_id,s.contract_id,c.name AS contract,s.updated_at,
        s.memo,s.source_partner_name,COALESCE(p.name,s.source_partner_name) AS partner,
        COALESCE(NULLIF(trim(o.label),''),o.name,'') AS org {invoice_fields}
        FROM {table} s LEFT JOIN ctr.contracts c ON c.id=s.contract_id
        LEFT JOIN ctr.partners p ON p.id=s.partner_id LEFT JOIN ops.my_org_units o ON o.id=s.my_org_unit_id
        WHERE s.id=%s AND NOT s.is_deleted {"FOR UPDATE OF s" if lock else ""}""",
        [pk],
    )
    records = rows(cur)
    if not records:
        raise Http404
    return records[0]


def target_kind(alias, source_kind, direction):
    field, positive, negative = (
        ("invoice_type", "sales", "purchase")
        if source_kind == "invoice"
        else ("transaction_type", "in", "out")
    )
    for code, target in ((positive, "claim"), (negative, "payment")):
        if direction == _semantic_code(alias, f"finance.value.{field}.{code}", code):
            return target
    return None


def candidates(cur, kind, source_kind, source):
    table, amount, date, key = TARGETS[kind]
    opposite = "transaction" if source_kind == "invoice" else "invoice"
    links = "fin.confirmed_links" if opposite == "transaction" else "fin.issued_invoice_links"
    cur.execute(
        f"""SELECT t.id,t.title,t.contract_id,t.status,t.{date} AS date,c.name AS contract,p.name AS partner,
          COALESCE(related.amount,0) AS related_amount,
          t.is_deleted,t.{amount} AS total, COALESCE(a.amount,0) AS assigned,
          t.{amount}-COALESCE((SELECT SUM(other.amount) FROM fin.confirmed_links other
            WHERE other.{key}=t.id AND other.{source_kind}_id IS NOT NULL
            AND other.{source_kind}_id<>%s),0) AS available,
          t.partner_id=%s AS partner_match,t.contract_id=%s AS contract_match,
          t.{amount}=%s AS amount_match,t.{date}=%s AS date_match
        FROM {table} t LEFT JOIN ctr.contracts c ON c.id=t.contract_id
        LEFT JOIN ctr.partners p ON p.id=t.partner_id
        LEFT JOIN fin.confirmed_links a ON a.{key}=t.id AND a.{source_kind}_id=%s
        LEFT JOIN (
            SELECT l.{key},r.my_org_unit_id,SUM(l.amount) AS amount
            FROM {links} l JOIN {SOURCES[opposite][0]} r ON r.id=l.{opposite}_id
            GROUP BY l.{key},r.my_org_unit_id
        ) related ON related.{key}=t.id AND related.my_org_unit_id=t.my_org_unit_id
        WHERE (NOT t.is_deleted OR a.amount IS NOT NULL) AND t.my_org_unit_id=%s
        ORDER BY (a.amount IS NOT NULL) DESC,contract_match DESC NULLS LAST,
          partner_match DESC NULLS LAST,amount_match DESC,date_match DESC NULLS LAST,t.title,t.id""",
        [
            source["id"],
            source["partner_id"],
            source["contract_id"],
            source["amount"],
            source["date"],
            source["id"],
            source["my_org_unit_id"],
        ],
    )
    return rows(cur)


def rank_targets(alias, target, options):
    status = _semantic_code(alias, f"finance.value.{target}_status.cancelled", "cancelled")
    for item in options:
        item["eligible"] = not item["is_deleted"] and item["status"] != status and item["available"] > 0
        item["recommended"] = (item["eligible"]
                               and sum(bool(item[key]) for key in ("amount_match", "contract_match",
                                                                    "partner_match", "date_match")) >= 2)
    options.sort(key=lambda item: (not item["assigned"], not item["recommended"]))


def recommend_documents(cur, alias, source, target, options):
    direction = "sales" if target == "claim" else "purchase"
    invoice_type = _semantic_code(alias, f"finance.value.invoice_type.{direction}", direction)
    cancelled = _semantic_code(alias, "finance.value.invoice_status.cancelled", "cancelled")
    cur.execute("""
        SELECT i.id,i.written_date,i.total_amount,i.approval_no,c.name AS contract,
               COALESCE(p.name,i.source_partner_name) AS partner,
               i.contract_id=%s AS contract_match,i.partner_id=%s AS partner_match,
               i.total_amount=%s AS amount_match
        FROM fin.tax_invoices i LEFT JOIN ctr.contracts c ON c.id=i.contract_id
        LEFT JOIN ctr.partners p ON p.id=i.partner_id
        WHERE NOT i.is_deleted AND i.my_org_unit_id=%s AND i.invoice_type=%s
          AND i.status IS DISTINCT FROM %s
          AND (i.contract_id=%s OR i.partner_id=%s OR
               (i.total_amount=%s AND abs(i.written_date-%s::date)<=60))
        ORDER BY contract_match DESC NULLS LAST,partner_match DESC NULLS LAST,
                 amount_match DESC,abs(i.written_date-%s::date),i.id LIMIT 5
    """, [source["contract_id"],source["partner_id"],source["amount"],source["my_org_unit_id"],
          invoice_type,cancelled,source["contract_id"],source["partner_id"],source["amount"],
          source["date"],source["date"]])
    invoices = rows(cur)
    matches = [str(item["contract_id"]) for item in options if item["recommended"] and item["contract_id"]]
    if source["contract_id"] or source["office_common"]:
        return [], invoices
    cur.execute("""SELECT 1 FROM fin.transaction_parts WHERE transaction_id=%s
                   UNION ALL SELECT 1 FROM fin.confirmed_links WHERE transaction_id=%s LIMIT 1""",
                [source["id"],source["id"]])
    if cur.fetchone():
        return [], invoices
    cur.execute(f"""SELECT id,code,name,({BILLING_PARTNER_SQL})=%s AS partner_match,id=ANY(%s::uuid[]) AS document_match
                   FROM ctr.contracts c WHERE org_unit_id=%s AND (({BILLING_PARTNER_SQL})=%s OR id=ANY(%s::uuid[]))
                   ORDER BY document_match DESC,partner_match DESC NULLS LAST,code DESC LIMIT 5""",
                [source["partner_id"],matches,source["my_org_unit_id"],source["partner_id"],matches])
    return rows(cur), invoices


def parse_allocations(post):
    result = {}
    for name in post:
        if not name.startswith("allocate_"):
            continue
        value = post[name].strip()
        if not value or value == "0":
            continue
        if not value.isascii() or not value.isdigit() or len(value) > 18:
            raise ValueError("배분액은 원 단위 양수로 입력하세요.")
        if int(value):
            result[UUID(name[9:])] = int(value)
    return result


def popup_allocations(post, options):
    """Edit one target without replacing allocations hidden by the search."""
    selected = UUID(post.get("candidate", ""))
    current = {row["id"]: row["assigned"] for row in options if row["assigned"]}
    if post.get("unlink") and selected in current:
        del current[selected]
    else:
        if not any(row["id"] == selected and row["eligible"] for row in options):
            raise ValueError
        amount = post.get("amount", "")
        if not amount.isascii() or not amount.isdigit() or len(amount) > 18 or not int(amount):
            raise ValueError
        current[selected] = int(amount)
    return current


def popup_summary(source, options):
    linked = [row for row in options if row["assigned"]]
    assigned = sum(row["assigned"] for row in linked)
    return {
        "target_total": sum(row["total"] for row in linked),
        "related_total": sum(row["related_amount"] for row in linked),
        "remaining": source["amount"] - assigned,
        "candidate_count": sum(1 for row in options if row["recommended"] and not row["assigned"]),
    }


@login_required
@require_http_methods(["GET", "POST"])
def reconcile(request, kind, record_id):
    write = request.method == "POST"
    alias = require_finance_access(request, write=write)
    if kind not in SOURCES:
        raise Http404
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        source = source_record(cur, kind, record_id, write)
        target = target_kind(alias, kind, source["direction"])
        if not target:
            return HttpResponseBadRequest("입출금 또는 매출·매입 구분을 확인하세요.")
        options = candidates(cur, target, kind, source)
        rank_targets(alias, target, options)
        contracts, invoices = [], []
        if kind == "transaction":
            contracts, invoices = recommend_documents(cur, alias, source, target, options)
        version = source["updated_at"].isoformat()
        if write:
            if version != request.POST.get("version"):
                return HttpResponseBadRequest(
                    "자료가 변경되었습니다. 새로고침 후 다시 확인하세요."
                )
            if "accept_contract" in request.POST:
                from .views_finance import _default_project_id

                choice = request.POST["accept_contract"]
                if choice not in {str(c["id"]) for c in contracts}:
                    return HttpResponseBadRequest("추천 계약을 다시 확인하세요.")
                cur.execute(f"""UPDATE fin.transactions t SET contract_id=%s,project_id=%s,
                               partner_id=COALESCE(t.partner_id, {BILLING_PARTNER_SQL}),updated_at=now()
                               FROM ctr.contracts c WHERE t.id=%s AND c.id=%s""", [choice, _default_project_id(alias, choice), record_id, choice])
                return redirect("tenant:finance_reconcile", kind=kind, record_id=record_id)
            try:
                if request.GET.get("popup") == "1" and not request.POST.get("start"):
                    amounts = popup_allocations(request.POST, options)
                else:
                    amounts = parse_allocations(request.POST)
            except ValueError:
                return HttpResponseBadRequest("연결 대상과 배분액을 확인하세요.")
            table, total, date, key = TARGETS[target]
            if request.POST.get("start"):
                if (
                    kind != "invoice"
                    or amounts
                    or any(o["assigned"] for o in options)
                    or not source["contract_id"]
                    or not source["my_org_unit_id"]
                    or source["amount"] <= 0
                ):
                    return HttpResponseBadRequest(
                        "계약과 귀속회사를 지정한 미연결 계산서를 선택하세요."
                    )
                extras = ",supply_amount,vat_amount" if target == "claim" else ""
                cur.execute(
                    f"""INSERT INTO {table}(title,contract_id,project_id,partner_id,my_org_unit_id,{date},{total}{extras})
                    SELECT %s,contract_id,project_id,partner_id,my_org_unit_id,written_date,total_amount{extras}
                    FROM fin.tax_invoices WHERE id=%s RETURNING id""",
                    [source["contract"], record_id],
                )
                amounts = {cur.fetchone()[0]: source["amount"]}
            if amounts:
                cur.execute(
                    f"""SELECT id FROM {table} WHERE id=ANY(%s::uuid[]) AND NOT is_deleted
                    AND my_org_unit_id=%s ORDER BY id FOR UPDATE""",
                    [list(map(str, amounts)), source["my_org_unit_id"]],
                )
                if {r[0] for r in cur.fetchall()} != set(amounts) or sum(
                    amounts.values()
                ) > source["amount"]:
                    return HttpResponseBadRequest(
                        "귀속회사와 원본 금액 범위를 확인하세요."
                    )
                cur.execute(
                    f"""SELECT t.id,t.{total}-COALESCE(sum(l.amount),0) FROM {table} t
                    LEFT JOIN fin.confirmed_links l ON l.{key}=t.id AND l.{kind}_id IS NOT NULL AND l.{kind}_id<>%s
                    WHERE t.id=ANY(%s::uuid[]) GROUP BY t.id""",
                    [record_id, list(map(str, amounts))],
                )
                if any(amounts[pk] > available for pk, available in cur.fetchall()):
                    return HttpResponseBadRequest(
                        "대상 건의 남은 배분 가능액을 초과했습니다."
                    )
            cur.execute(f"DELETE FROM fin.allocations WHERE {kind}_id=%s", [record_id])
            cur.execute(
                f"UPDATE {SOURCES[kind][0]} SET claim_id=NULL,payment_request_id=NULL,updated_at=now() WHERE id=%s",
                [record_id],
            )
            cur.executemany(
                f"INSERT INTO fin.allocations({kind}_id,{key},amount) VALUES(%s,%s,%s)",
                [(record_id, pk, value) for pk, value in amounts.items()],
            )
            return redirect("tenant:finance_reconcile", kind=kind, record_id=record_id)
    return render(
        request,
        "geoflow_ops/finance/_source_popup.html" if request.GET.get("popup") == "1" else "geoflow_ops/finance/reconcile.html",
        {
            "source": source,
            "kind": kind,
            "target": target,
            "options": options,
            "summary": popup_summary(source, options),
            "recommended_contracts": contracts,
            "recommended_invoices": invoices,
            "version": version,
            "assigned": sum(o["assigned"] for o in options),
            "can_write": can_edit_finance(request),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def claim_document(request, record_id, kind):
    write = request.method == "POST"
    alias = require_finance_access(request, write=write)
    if kind not in ("bill", "statement"):
        raise Http404
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute(
            """SELECT c.title,c.claim_date AS date,k.name AS contract,p.name AS recipient,
            o.name AS issuer,o.biz_no,c.my_org_unit_id,c.supply_amount AS supply,c.vat_amount AS vat,c.total_amount AS total
            FROM fin.claims c LEFT JOIN ctr.contracts k ON k.id=c.contract_id
            LEFT JOIN ctr.partners p ON p.id=c.partner_id LEFT JOIN ops.my_org_units o ON o.id=c.my_org_unit_id
            WHERE c.id=%s AND NOT c.is_deleted FOR UPDATE OF c""",
            [record_id],
        )
        data = rows(cur)
        if not data:
            raise Http404
        company = data[0].pop("my_org_unit_id")
        accounts = []
        if kind == "bill":
            cur.execute(
                """SELECT id,bank_name,account_name,account_number,holder FROM fin.accounts
                WHERE my_org_unit_id=%s AND active AND NOT is_deleted ORDER BY bank_name,account_name""",
                [company],
            )
            accounts = rows(cur)
        if write and request.POST.get("account"):
            account = next(
                (a for a in accounts if str(a["id"]) == request.POST["account"]), None
            )
            if not account:
                return HttpResponseBadRequest("같은 귀속회사의 입금 계좌를 선택하세요.")
            data[0]["bank_account"] = {
                key: value for key, value in account.items() if key != "id"
            }
        if write:
            if request.POST.get("submit") and kind == "bill":
                cur.execute(
                    "UPDATE fin.claim_documents SET submitted_at=COALESCE(submitted_at,now()) WHERE claim_id=%s AND kind=%s",
                    [record_id, kind],
                )
            else:
                cur.execute(
                    """INSERT INTO fin.claim_documents(claim_id,kind,contents) VALUES(%s,%s,%s)
                    ON CONFLICT DO NOTHING""",
                    [record_id, kind, json.dumps(data[0], default=str)],
                )
            return redirect(
                "tenant:finance_claim_document", record_id=record_id, kind=kind
            )
        cur.execute(
            "SELECT contents::text,issued_at,submitted_at FROM fin.claim_documents WHERE claim_id=%s AND kind=%s",
            [record_id, kind],
        )
        saved = cur.fetchone()
    return render(
        request,
        "geoflow_ops/finance/claim_document.html",
        {
            "data": json.loads(saved[0]) if saved else data[0],
            "kind": kind,
            "accounts": accounts,
            "record_id": record_id,
            "issued": saved and saved[1],
            "submitted": saved and saved[2],
            "can_write": can_edit_finance(request),
        },
    )


def save_record(request, alias, kind, save):
    """Serialize ordinary edits with reconciliation and preserve existing links."""
    pk = request.POST.get("record_id")
    if not pk:
        if request.POST.get("claim_id") or request.POST.get("payment_request_id"):
            return HttpResponseBadRequest("저장한 원본의 연결 화면에서 확정하세요.")
        return save(request)
    try:
        pk = UUID(pk)
    except ValueError:
        return HttpResponseBadRequest("대상을 확인하세요.")
    is_source = kind in SOURCES
    table, amount, _, _ = (SOURCES if is_source else TARGETS)[kind]
    key = f"{kind}_id" if is_source else TARGETS[kind][3]
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute(
            f"SELECT * FROM {table} WHERE id=%s AND NOT is_deleted FOR UPDATE", [pk]
        )
        records = rows(cur)
        if not records:
            raise Http404
        record = records[0]
        if kind == "transaction":
            cur.execute("SELECT 1 FROM fin.transaction_parts WHERE transaction_id=%s LIMIT 1", [pk])
            if cur.fetchone():
                return HttpResponseBadRequest("분할 거래는 금액 분할 화면에서 수정하세요.")
        cur.execute(f"SELECT 1 FROM fin.confirmed_links WHERE {key}=%s LIMIT 1", [pk])
        linked = bool(cur.fetchone())
        if is_source:
            post = request.POST.copy()
            for field in ("claim_id", "payment_request_id"):
                post[field] = str(record[field] or "")
            request._post = post
        if linked:
            from .views_finance import _money

            value = (
                _money(request.POST.get("supply_amount"))
                + _money(request.POST.get("vat_amount"))
                if amount == "total_amount"
                else _money(request.POST.get("amount"))
            )
            fields = ["my_org_unit_id", "contract_id"]
            if is_source:
                fields.append(SOURCES[kind][2])
            if value != record[amount] or any(
                str(record[f] or "") != (request.POST.get(f) or "") for f in fields
            ):
                return HttpResponseBadRequest(
                    "금액·구분·귀속을 수정하려면 연결 내역에서 기존 배분을 먼저 해제하세요."
                )
        return save(request)


@login_required
@require_http_methods(["GET"])
def claim_detail(request, record_id=None):
    from .finance_pages_v2 import _master_data
    from .views_finance import _setting_options

    alias = require_finance_access(request, write=record_id is None)
    types = _setting_options(alias, "finance.claim_type")
    context = {"id":record_id, "types":types, "progress_code":_semantic_code(alias, "finance.value.claim_type.progress", "progress"),
               "can_write":can_edit_finance(request)}
    if context["can_write"]:
        orgs, contracts, partners, _, _ = _master_data(alias)
        context.update(org_units=orgs,contracts=contracts,partners=partners)
    if record_id is None:
        for c in context["contracts"]:
            if c["id"] == request.GET.get("contract"):
                context["claim"] = dict(contract_id=c["id"], partner_id=c["client_id"], my_org_unit_id=c["org_unit_id"])
                break
        return render(request,"geoflow_ops/finance/claim_detail.html",context)
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT c.title,k.name AS contract,p.name AS partner,c.total_amount,c.claim_date,c.claim_type,c.installment,
                c.contract_id::text,c.partner_id::text,c.my_org_unit_id::text,c.supply_amount,c.vat_amount,c.memo,
                c.expected_receipt_date AS expected,COALESCE(s.settled,0) AS received,
                c.total_amount-COALESCE(s.settled,0) AS balance
            FROM fin.claims c LEFT JOIN ctr.contracts k ON k.id=c.contract_id
            LEFT JOIN ctr.partners p ON p.id=c.partner_id LEFT JOIN fin.settlements s ON s.claim_id=c.id
            WHERE c.id=%s AND NOT c.is_deleted""",
            [record_id],
        )
        claims = rows(cur)
        if not claims:
            raise Http404
        cur.execute(
            """SELECT l.invoice_id,l.transaction_id,l.amount,
                COALESCE(i.issued_date,i.written_date,t.transaction_date) AS date,i.approval_no
            FROM fin.confirmed_links l LEFT JOIN fin.tax_invoices i ON i.id=l.invoice_id
            LEFT JOIN fin.transactions t ON t.id=l.transaction_id WHERE l.claim_id=%s
            ORDER BY date DESC NULLS LAST""",
            [record_id],
        )
        links = rows(cur)
        cur.execute(
            "SELECT kind,issued_at,submitted_at FROM fin.claim_documents WHERE claim_id=%s",
            [record_id],
        )
        documents = {r["kind"]: r for r in rows(cur)}
    return render(
        request,
        "geoflow_ops/finance/claim_detail.html",
        {
            **context,
            "type_label":next((t["name"] for t in types if t["code"]==claims[0]["claim_type"]), ""),
            "invoice_ids":[row["invoice_id"] for row in links if row["invoice_id"]],
            "claim": claims[0],
            "id": record_id,
            "links": links,
            "documents": documents,
        },
    )
