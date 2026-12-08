from __future__ import annotations

from django.core.paginator import Paginator
from django.db import connections
from django.http import JsonResponse
from django.shortcuts import render

from control.gf_authz.permissions import gf_has_role

from . import finance_pages_v2 as v2
from .services.entity_access import require_tenant_context
from .services.finance_lists import filter_sources, period_filter
from .services.finance_access import can_edit_finance


SESSION_KEY = "finance_org_filter"


def _selected_org(request, org_units):
    valid = {str(item["id"]): item for item in org_units}
    if "org" in request.GET:
        value = str(request.GET.get("org") or "").strip()
        if value and value.lower() not in {"all", "*"} and value in valid:
            request.session[SESSION_KEY] = value
            request.session.modified = True
            return value
        request.session.pop(SESSION_KEY, None)
        request.session.modified = True
        return ""
    value = str(request.session.get(SESSION_KEY) or "").strip()
    if value in valid:
        return value
    if value:
        request.session.pop(SESSION_KEY, None)
        request.session.modified = True
    return ""


def _filter_rows(rows, org_id):
    if not org_id:
        return rows
    return [row for row in rows if str(row.get("org_unit_id") or "") == str(org_id)]


def balance_totals(alias, org_id="", contract_id=""):
    totals = {}
    for key, table, amount, link, cancelled in (
        ("receivable", "claims", "total_amount", "claim_id", "claim_status"),
        ("payable", "payment_requests", "amount", "payment_request_id", "payment_status"),
    ):
        code = v2.legacy._semantic_code(alias, f"finance.value.{cancelled}.cancelled", "cancelled")
        with connections[alias].cursor() as cur:
            cur.execute(f"""SELECT COALESCE(sum(greatest(t.{amount}-coalesce(s.settled,0),0)),0)
                FROM fin.{table} t LEFT JOIN fin.settlements s ON s.{link}=t.id
                WHERE NOT t.is_deleted AND t.status IS DISTINCT FROM %s
                AND (%s='' OR t.my_org_unit_id::text=%s) AND (%s='' OR t.contract_id::text=%s)""",
                [code,org_id,org_id,contract_id,contract_id])
            totals[key] = cur.fetchone()[0]
    return totals


def finance_section(request, section="claims"):
    alias = require_tenant_context(request)
    org_units, contracts, partners, accounts, cards = v2._master_data(alias)
    selected_org = _selected_org(request, org_units)
    claims, invoices, payments, transactions = v2._rows(alias, section)
    claims = _filter_rows(claims, selected_org)
    invoices = _filter_rows(invoices, selected_org)
    payments = _filter_rows(payments, selected_org)
    transactions = _filter_rows(transactions, selected_org)
    outstanding = request.GET.get("outstanding") == "1"
    if outstanding:
        for key, items in (("claim_status", claims), ("payment_status", payments)):
            cancelled = v2.legacy._semantic_code(alias, f"finance.value.{key}.cancelled", "cancelled")
            items[:] = [r for r in items if r["balance"] > 0 and r["status"] != cancelled]
    if request.GET.get("id"):
        if section == "payments":
            payments = [r for r in payments if r["id"] == request.GET["id"]]
        invoices = [r for r in invoices if r["id"] == request.GET["id"]]
    if selected_org:
        accounts = [a for a in accounts if str(a.get("org_unit_id") or "") == selected_org]
        cards = [c for c in cards if str(c.get("org_unit_id") or "") == selected_org]
    ledger = {}
    period = None
    if section in ("ledger", "invoices"):
        invoice = section == "invoices"
        source = invoices if invoice else transactions
        period = period_filter(request.GET, source, "written_date" if invoice else "date")
        field = "invoice_type" if invoice else "transaction_type"
        codes = ("sales", "purchase") if invoice else ("in", "out")
        directions = {key: v2.legacy._semantic_code(alias, f"finance.value.{field}.{code}", code)
                      for key, code in zip(("in", "out"), codes)}
        filtered = filter_sources(request.GET, source, period, invoice=invoice, directions=directions)
        if invoice:
            invoices = filtered
        else:
            transactions = filtered
    if section == "ledger":
        from .services.ledger_reporting import annual_ledger, category_rules
        rules = category_rules(alias)
        month = period["month"]
        direction = request.GET.get("direction", "")
        transactions, ledger = annual_ledger(
            transactions, rules, str(period["year"]), request.GET.get("attribution", ""),
            directions["in"], directions["out"],
        )
        names = {r["code"]: r["name"] for r in rules if not r.get("active", True)}
        for row in transactions:
            row["inactive_category"] = names.get(row.get("category"))
        ledger.update(active_rules=[r for r in rules if r.get("active", True)], rules=rules, month=month, direction=direction)
        if can_edit_finance(request):
            from .finance_ledger_tools import rules_for
            ledger["recurring"] = rules_for(alias, selected_org)
        batch = request.GET.get("batch")
        if batch:
            ledger["batch"] = batch
            transactions = [row for row in transactions if row["batch"] == batch]
    listing = {"claims":claims, "payments":payments, "ledger":transactions, "invoices":invoices}
    summary = {}
    if section in ("claims","payments"):
        claim = section == "claims"
        key = "claim_status" if claim else "payment_status"
        cancelled = v2.legacy._semantic_code(alias, f"finance.value.{key}.cancelled", "cancelled")
        active = [r for r in listing[section] if r["status"] != cancelled]
        summary = dict(total=sum(r["total" if claim else "amount"] or 0 for r in active),
                       settled=sum(r["received" if claim else "paid"] or 0 for r in active),
                       balance=sum(max(r["balance"],0) for r in active))
    size = 30 if request.GET.get("size") == "30" else 15
    if period:
        size = {"10": 10, "25": 25, "50": 50}.get(request.GET.get("size"), 10)
    page = Paginator(listing[section], size).get_page(request.GET.get("page"))
    listing[section] = page.object_list
    listing["transactions"] = listing.pop("ledger")
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "geoflow_ops/finance/finance_section.html", {
        "finance_section": section,
        "ledger": ledger,
        "outstanding": outstanding,
        "summary": summary,
        "progress_code": v2.legacy._semantic_code(alias, "finance.value.claim_type.progress", "progress") if section == "claims" else None,
        "org_units": org_units,
        "finance_selected_org": selected_org,
        "contracts": contracts,
        "partners": partners,
        "accounts": accounts,
        "cards": cards,
        **listing,
        "page":page,
        "period": period,
        "sizes": (10, 25, 50),
        "numbers": page.paginator.get_elided_page_range(page.number, on_each_side=2, on_ends=1),
        "query":query.urlencode(),
        "refs": v2._refs(alias),
        "can_write": can_edit_finance(request),
        "can_hard_delete": can_edit_finance(request) and gf_has_role(request, "tenant_admin"),
    })


def org_options(request):
    alias = require_tenant_context(request)
    org_units, _, _, _, _ = v2._master_data(alias)
    selected_org = _selected_org(request, org_units)
    return JsonResponse({
        "selected": selected_org,
        "options": [
            {"id": str(item["id"]), "name": (item.get("label") or "").strip() or item["name"], "type": item.get("type") or "", "biz_no": item.get("biz_no") or ""}
            for item in org_units
        ],
    })
