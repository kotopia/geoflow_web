"""Company-scoped bank import rules and cost breakdowns."""
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connections, transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from .finance_settlement import rows, source_record
from .services.finance_access import require_finance_access
from .services.ledger_reporting import category_rules


def normalized(value):
    return " ".join((value or "").casefold().split())


def rules_for(alias, org=""):
    with connections[alias].cursor() as cur:
        cur.execute("""
            SELECT r.id, r.pattern, r.org_id::text AS org, COALESCE(NULLIF(trim(o.label),''),o.name) AS company, r.direction,
                r.enabled, v.code, v.name AS category, r.office, r.contract_id::text AS contract_id,
                c.name AS contract, r.partner_id::text AS partner_id, p.name AS partner,
                (v.active AND (r.contract_id IS NULL OR c.org_unit_id=r.org_id)
                 AND (r.partner_id IS NULL OR COALESCE(p.status,'') NOT IN ('inactive','deleted'))) AS usable
            FROM fin.ledger_rules r JOIN ops.my_org_units o ON o.id=r.org_id
            JOIN ops.settings_nodes v ON v.id=r.category_id
            JOIN ops.settings_nodes parent ON parent.id=v.parent_id AND parent.field_ref='finance.transaction_category'
            LEFT JOIN ctr.contracts c ON c.id=r.contract_id LEFT JOIN ctr.partners p ON p.id=r.partner_id
            WHERE (%s='' OR r.org_id::text=%s) ORDER BY o.name,r.pattern
        """, [org, org])
        return rows(cur)


def apply_rules(alias, preview_rows):
    lookup = {(r["org"], r["direction"], r["pattern"]): r for r in rules_for(alias)
              if r["enabled"] and r["usable"]}
    for row in preview_rows:
        data = row["payload"]
        rule = lookup.get((data["my_org_unit_id"], data["transaction_type"], normalized(data["description"])))
        if not rule or not row["selectable"] or not rule["pattern"]:
            continue
        target = "office" if rule["office"] else rule["contract_id"]
        values = {"category_code": rule["code"], "contract_id": target, "partner_id": rule["partner_id"]}
        if any(data.get(key) and value and str(data[key]) != value for key, value in values.items()):
            row["rule_notice"] = "규칙과 원문이 달라 확인 필요"
            continue
        for key, value in values.items():
            if value:
                data[key] = value
        row["rule_org"] = rule["org"]
        row["rule_notice"] = "반복 규칙 적용"


@login_required
@require_POST
def rule_save(request):
    alias = require_finance_access(request, write=True)
    try:
        pk = UUID(request.POST.get("id", ""))
    except ValueError:
        return HttpResponseBadRequest("거래 또는 규칙을 확인하세요.")
    action = request.POST.get("action")
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        if action == "remember":
            cur.execute("""
                SELECT t.my_org_unit_id,t.transaction_type,t.description,v.id,t.contract_id,t.office_common,t.partner_id
                FROM fin.transactions t JOIN ops.settings_nodes v ON v.code=t.category_code
                JOIN ops.settings_nodes c ON c.id=v.parent_id AND c.field_ref='finance.transaction_category'
                WHERE t.id=%s AND NOT t.is_deleted AND v.active AND v.node_type='value'
                AND t.my_org_unit_id IS NOT NULL FOR UPDATE OF t
            """, [pk])
            record = cur.fetchone()
            if not record or not 1 <= len(normalized(record[2])) <= 500:
                return HttpResponseBadRequest("귀속회사·적요·분류를 먼저 지정하세요.")
            cur.execute("SELECT 1 FROM fin.transaction_parts WHERE transaction_id=%s", [pk])
            if cur.fetchone():
                return HttpResponseBadRequest("분할 거래는 규칙으로 사용할 수 없습니다.")
            cur.execute("""
                INSERT INTO fin.ledger_rules(org_id,direction,pattern,category_id,contract_id,office,partner_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (org_id,direction,pattern) DO UPDATE SET category_id=excluded.category_id,
                    contract_id=excluded.contract_id, office=excluded.office, partner_id=excluded.partner_id, enabled=true
            """, [record[0], record[1], normalized(record[2]), *record[3:]])
        elif action in ("enable", "disable"):
            cur.execute("UPDATE fin.ledger_rules SET enabled=%s WHERE id=%s", [action == "enable", pk])
        elif action == "delete":
            cur.execute("DELETE FROM fin.ledger_rules WHERE id=%s", [pk])
        else:
            return HttpResponseBadRequest("규칙 작업을 확인하세요.")
    messages.success(request, "반복 거래 규칙을 반영했습니다.")
    return redirect("tenant:finance_ledger")


def parse_parts(post, categories, contracts, total):
    amounts, codes, targets = (post.getlist(k) for k in ("amount", "category", "target"))
    if len(amounts) < 2 or not len(amounts) == len(codes) == len(targets):
        raise ValueError("분할 항목을 두 개 이상 입력하세요.")
    result = []
    for amount, code, target in zip(amounts, codes, targets):
        if not amount.isascii() or not amount.isdigit() or len(amount) > 18 or int(amount) <= 0:
            raise ValueError("분할 금액은 1원 이상 정수로 입력하세요.")
        if code not in categories or (target not in ("", "office") and target not in contracts):
            raise ValueError("분류와 같은 회사의 계약을 확인하세요.")
        result.append((int(amount), categories[code], target if target in contracts else None, target == "office"))
    if sum(item[0] for item in result) != total:
        raise ValueError("분할액의 합계가 원본 거래 금액과 일치해야 합니다.")
    return result


@login_required
@require_http_methods(["GET", "POST"])
def split_transaction(request, record_id):
    alias = require_finance_access(request, write=True)
    write = request.method == "POST"
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        source = source_record(cur, "transaction", record_id, write)
        version = source["updated_at"].isoformat()
        cur.execute("SELECT id::text AS id,code,name FROM ctr.contracts WHERE org_unit_id=%s ORDER BY code DESC",
                    [source["my_org_unit_id"]])
        contracts = rows(cur)
        categories = [v for v in category_rules(alias) if v["active"]]
        if write:
            if request.POST.get("version") != version:
                return HttpResponseBadRequest("거래가 변경되었습니다. 다시 조회하세요.")
            parts = []
            if request.POST.get("action") != "reset":
                try:
                    parts = parse_parts(request.POST, {v["code"]: v["id"] for v in categories},
                                        {c["id"] for c in contracts}, source["amount"])
                except ValueError as exc:
                    return HttpResponseBadRequest(str(exc))
            cur.execute("DELETE FROM fin.transaction_parts WHERE transaction_id=%s", [record_id])
            if parts:
                cur.executemany("""INSERT INTO fin.transaction_parts
                    (transaction_id,line,amount,category_id,contract_id,office) VALUES(%s,%s,%s,%s,%s,%s)""",
                    [(record_id, i, *part) for i, part in enumerate(parts, 1)])
            cur.execute("UPDATE fin.transactions SET updated_at=now() WHERE id=%s", [record_id])
            return redirect(f"{reverse('tenant:finance_ledger')}?year={source['date'].year}")
        cur.execute("""SELECT p.amount,v.code,CASE WHEN p.office THEN 'office' ELSE p.contract_id::text END AS target
            FROM fin.transaction_parts p JOIN ops.settings_nodes v ON v.id=p.category_id
            WHERE p.transaction_id=%s ORDER BY p.line""", [record_id])
        parts = rows(cur)
    return render(request, "geoflow_ops/finance/ledger_split.html", dict(
        source=source, version=version, parts=parts or [{}, {}], existing=bool(parts),
        categories=categories, contracts=contracts))


def suggest_invoices(alias, preview_rows):
    """Prefill a unique issued invoice without creating a settlement or replacing a rule."""
    from collections import defaultdict
    from datetime import date
    from decimal import Decimal

    from .finance_import_views_v2 import _norm_company
    from .views_finance import _semantic_code

    pending = [row for row in preview_rows if row.get("selectable") and not row.get("duplicate")
               and not row.get("rule_notice") and row["payload"].get("my_org_unit_id")
               and row["payload"].get("transaction_date") and not row["payload"].get("contract_id")]
    if not pending:
        return

    def code(key):
        return _semantic_code(alias, "finance.value." + key, key.split(".")[-1])

    incoming = code("transaction_type.in")
    directions = {code("invoice_type.sales"): incoming, code("invoice_type.purchase"): code("transaction_type.out")}
    by_amount = defaultdict(list)
    with connections[alias].cursor() as cur:
        cur.execute("""
            SELECT i.id,i.my_org_unit_id::text,i.invoice_type,i.total_amount,i.written_date,
                   i.partner_id::text,p.name,i.contract_id::text
            FROM fin.tax_invoices i
            JOIN ctr.partners p ON p.id=i.partner_id AND COALESCE(p.status,'') NOT IN ('inactive','deleted')
            JOIN ctr.contracts c ON c.id=i.contract_id AND c.org_unit_id=i.my_org_unit_id
            WHERE NOT i.is_deleted AND i.my_org_unit_id=ANY(%s::uuid[])
              AND i.total_amount=ANY(%s::numeric[]) AND i.total_amount>0
              AND i.status IS DISTINCT FROM %s
              AND (i.issued_date IS NOT NULL OR NULLIF(i.approval_no,'') IS NOT NULL OR i.status=%s)
              AND NOT EXISTS (SELECT 1 FROM fin.invoice_bank_links b WHERE b.invoice_id=i.id)
              AND NOT EXISTS (
                SELECT 1 FROM fin.confirmed_links l JOIN fin.settlements s
                  ON s.claim_id=l.claim_id OR s.payment_request_id=l.payment_request_id
                WHERE l.invoice_id=i.id AND s.settled>0)
        """, [list({r["payload"]["my_org_unit_id"] for r in pending}),
              list({Decimal(r["payload"]["amount"]) for r in pending}),
              code("invoice_status.cancelled"), code("invoice_status.issued")])
        for pk, org, kind, amount, day, partner, name, contract in cur.fetchall():
            if kind in directions and day:
                by_amount[org, directions[kind], amount].append((pk, day, partner, name, contract))
    enabled = any(r["active"] and r["code"] == "contract_payment" for r in category_rules(alias))
    hits = defaultdict(list)
    for row in pending:
        data = row["payload"]
        org = data["my_org_unit_id"]
        day = date.fromisoformat(data["transaction_date"])
        key = org, data["transaction_type"], Decimal(data["amount"])
        raw = _norm_company(data.get("source_partner_name") or data.get("description"))
        for pk, written, partner, name, contract in by_amount[key]:
            if not 0 <= (day - written).days <= 60:
                continue
            if data.get("partner_id"):
                if str(data["partner_id"]) != partner:
                    continue
            elif not raw or raw != _norm_company(name):
                continue
            hits[pk].append((row, partner, contract))
            row["invoice_count"] = row.get("invoice_count", 0) + 1
    for matches in hits.values():
        for row, partner, contract in matches:
            if len(matches) != 1 or row["invoice_count"] != 1:
                row["rule_notice"] = "계산서 후보 중복 · 확인 필요"
                continue
            data = row["payload"]
            data.update(contract_id=contract, partner_id=partner)
            if enabled and data["transaction_type"] == incoming and not data.get("category_code"):
                data["category_code"] = "contract_payment"
            row["rule_org"] = data["my_org_unit_id"]
            row["rule_notice"] = "발급 계산서 일치 · 연결 전"
