"""Tenant finance views. Settlement balances and actual bank movements stay separate."""

import json
from datetime import date

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connections
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from . import finance_pages_v2 as v2
from .finance_pages_v4 import _selected_org
from .services.entity_access import authorize_scope_read, has_scope_permission
from .services.finance_access import can_edit_finance, require_finance_access
from .services.ledger_reporting import category_rules


def records(alias, org="", contract=""):
    result = []
    for kind, table, key, amount, due, day, status in (
        (
            "claim",
            "claims",
            "claim_id",
            "total_amount",
            "coalesce(t.expected_receipt_date,t.due_date)",
            "claim_date",
            "claim_status",
        ),
        (
            "payment",
            "payment_requests",
            "payment_request_id",
            "amount",
            "t.due_date",
            "request_date",
            "payment_status",
        ),
    ):
        cancelled = v2.legacy._semantic_code(
            alias, f"finance.value.{status}.cancelled", "cancelled"
        )
        with connections[alias].cursor() as cur:
            cur.execute(
                f"""
                SELECT t.id, t.contract_id::text, t.title, t.{day}, {due}, t.{amount},
                       coalesce(s.settled,0), p.name, k.name
                FROM fin.{table} t LEFT JOIN fin.settlements s ON s.{key}=t.id
                LEFT JOIN ctr.partners p ON p.id=t.partner_id
                LEFT JOIN ctr.contracts k ON k.id=t.contract_id
                WHERE NOT t.is_deleted AND t.status IS DISTINCT FROM %s
                  AND (%s='' OR t.my_org_unit_id::text=%s)
                  AND (%s='' OR t.contract_id::text=%s)
                ORDER BY t.{day} DESC NULLS LAST,t.id
            """,
                [cancelled, org, org, contract, contract],
            )
            for uid, cid, title, issued, deadline, total, settled, partner, name in cur:
                result.append(
                    dict(
                        id=uid,
                        cid=cid,
                        kind=kind,
                        title=title,
                        issued=issued,
                        due=deadline,
                        total=total or 0,
                        settled=settled,
                        partner=partner,
                        name=name,
                        balance=max((total or 0) - settled, 0),
                    )
                )
    return result


def contracts_for(alias, org, contract, rows):
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT k.id::text,k.name,p.name,k.amount,k.code
            FROM ctr.contracts k LEFT JOIN ctr.partners p ON p.id=k.client_id
            WHERE (%s='' OR k.org_unit_id::text=%s) AND (%s='' OR k.id::text=%s)
            ORDER BY k.start_date DESC NULLS LAST,k.code DESC""",
            [org, org, contract, contract],
        )
        items = {
            uid: dict(
                id=uid,
                name=name,
                client=client,
                amount=amount,
                code=code,
                billed=0,
                received=0,
                remaining=0,
                paid=0,
                payable=0,
                spent=0,
                supply=None,
                budget=None,
                profit=None,
                left=None,
                unbilled=None,
            )
            for uid, name, client, amount, code in cur.fetchall()
        }
    for r in rows:
        c = items.get(r["cid"])
        if c and r["kind"] == "claim":
            c["billed"] += r["total"]
            c["received"] += r["settled"]
            c["remaining"] += r["balance"]
        elif c:
            c["paid"] += r["settled"]
            c["payable"] += r["balance"]
    for c in items.values():
        if c["amount"] is not None:
            c["unbilled"] = c["amount"] - c["billed"]
        if c["billed"]:
            c["rate"] = round(100 * c["received"] / c["billed"], 1)
    return items


def movements(alias, org, today, count):
    start = today.year * 12 + today.month - count
    months = {}
    for i in range(start, start + count):
        d = date(i // 12, i % 12 + 1, 1)
        months[d] = dict(month=d, deposit=0, withdrawal=0)
    incoming, outgoing = directions(alias)
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT date_trunc('month',transaction_date)::date,transaction_type,sum(amount)
            FROM fin.transactions WHERE NOT is_deleted AND transaction_date BETWEEN %s AND %s
            AND (%s='' OR my_org_unit_id::text=%s) GROUP BY 1,2""",
            [min(months), today, org, org],
        )
        for d, kind, amount in cur.fetchall():
            if kind in (incoming, outgoing):
                months[d]["deposit" if kind == incoming else "withdrawal"] = amount
    peak = max(1, *(max(m["deposit"], m["withdrawal"]) for m in months.values()))
    for i, m in enumerate(months.values()):
        m.update(x=round(600 * i / (count - 1)), net=m["deposit"] - m["withdrawal"])
        for key in ("deposit", "withdrawal"):
            m[key + "_y"] = 150 - round(150 * m[key] / peak)
    return list(months.values())


def directions(alias):
    return tuple(
        v2.legacy._semantic_code(alias, "finance.value.transaction_type." + k, k)
        for k in ("in", "out")
    )


def cost_report(alias, items, org="", contract=""):
    rules = category_rules(alias)
    costs = {}
    incoming, outgoing = directions(alias)
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT CASE WHEN p.line IS NULL THEN t.contract_id ELSE p.contract_id END::text,
                       coalesce(v.code,t.category_code), t.transaction_type, sum(coalesce(p.amount,t.amount))
                FROM fin.transactions t LEFT JOIN fin.transaction_parts p ON p.transaction_id=t.id
                LEFT JOIN ops.settings_nodes v ON v.id=p.category_id
                WHERE NOT t.is_deleted AND (%s='' OR t.my_org_unit_id::text=%s)
                AND (%s='' OR (CASE WHEN p.line IS NULL THEN t.contract_id ELSE p.contract_id END)::text=%s)
                GROUP BY 1,2,3""",
            [org, org, contract, contract],
        )
        codes = {r["code"]: r["id"] for r in rules if r["treatment"] == "expense"}
        for cid, code, kind, amount in cur.fetchall():
            if cid in items and code in codes and kind in (incoming, outgoing):
                delta = amount if kind == outgoing else -amount
                items[cid]["spent"] += delta
                costs[codes[code]] = costs.get(codes[code], 0) + delta
        cur.execute("SELECT to_regclass('fin.contract_budgets')")
        ready = bool(cur.fetchone()[0])
        if ready:
            cur.execute(
                """SELECT contract_id::text,supply,amounts::text,revision FROM fin.contract_budgets
                           WHERE (%s='' OR contract_id::text=%s)""",
                [contract, contract],
            )
            for cid, supply, raw, rev in cur.fetchall():
                if cid in items:
                    amounts = json.loads(raw)
                    budget = sum(amounts.values())
                    c = items[cid]
                    c.update(
                        supply=supply,
                        amounts=amounts,
                        revision=rev,
                        budget=budget,
                        profit=supply - budget,
                        margin=round(100 * (supply - budget) / supply, 1),
                        left=budget - c["spent"],
                    )
    lines = []
    if contract:
        amounts = items[contract].get("amounts", {})
        for r in rules:
            key = r["id"]
            if (r["treatment"] == "expense" and r["active"]) or key in amounts or key in costs:
                amount, spent = amounts.get(key, 0), costs.get(key, 0)
                lines.append(
                    dict(
                        **r,
                        amount=amount,
                        spent=spent,
                        left=amount - spent,
                        percent=round(100 * spent / amount, 1) if amount else None,
                    )
                )
        if set(amounts) - {r["id"] for r in lines}:
            ready = False
    return ready, lines


def save_budget(alias, cid, data, lines):
    def number(key):
        raw = data.get(key, "")
        if not raw.isascii() or not raw.isdigit() or len(raw) > 18:
            raise ValueError
        return int(raw)

    try:
        supply, revision = number("supply"), number("revision")
        amounts = {r["id"]: number("cost_" + r["id"]) for r in lines}
        if not supply or not sum(amounts.values()):
            raise ValueError
    except ValueError:
        return HttpResponse("공급가액과 예산 합계를 1원 이상 입력하세요.", status=400)
    with connections[alias].cursor() as cur:
        if revision:
            cur.execute(
                """UPDATE fin.contract_budgets SET supply=%s, amounts=%s::jsonb,revision=revision+1
                           WHERE contract_id=%s AND revision=%s""",
                [supply, json.dumps(amounts), cid, revision],
            )
        else:
            cur.execute(
                """INSERT INTO fin.contract_budgets(contract_id,supply,amounts)
                           VALUES(%s,%s,%s::jsonb) ON CONFLICT DO NOTHING""",
                [cid, supply, json.dumps(amounts)],
            )
        if not cur.rowcount:
            return HttpResponse(
                "다른 사용자가 변경했습니다. 새로고침 후 확인하세요.", status=409
            )
    return redirect(reverse("tenant:contract_finance", args=[cid]) + "?tab=budget")


@login_required
@require_http_methods(["GET", "POST"])
def contract_finance(request, contract_id):
    alias = require_finance_access(request, write=request.method == "POST")
    if not authorize_scope_read(request, alias, "contract", contract_id):
        raise PermissionDenied
    cid = str(contract_id)
    rows = records(alias, contract=cid)
    items = contracts_for(alias, "", cid, rows)
    if cid not in items:
        raise Http404
    tab = request.GET.get("tab", "claim")
    if tab not in ("claim", "payment", "ledger", "budget"):
        raise Http404
    ctx = dict(
        c=items[cid],
        tab=tab,
        rows=[r for r in rows if r["kind"] == tab],
        can_write=can_edit_finance(request),
    )
    if tab == "budget":
        ready, lines = cost_report(alias, items, contract=cid)
        if request.method == "POST" and ready:
            return save_budget(alias, cid, request.POST, lines)
        ctx.update(ready=ready, lines=lines)
    if request.method == "POST":
        raise PermissionDenied
    if tab == "ledger":
        ctx["transactions"] = v2._rows(alias, "ledger", contract_id=cid)[3]
        ctx["incoming"], ctx["outgoing"] = directions(alias)
    return render(request, "geoflow_ops/finance/contract_finance.html", ctx)


@login_required
@require_GET
def overview(request):
    alias = require_finance_access(request)
    with connections[alias].cursor() as cur:
        cur.execute("SELECT id::text FROM ops.my_org_units")
        org = _selected_org(request, [{"id": r[0]} for r in cur.fetchall()])
    today = timezone.localdate()
    mode = request.GET.get("view", "overview")
    rows = records(alias, org)
    items = contracts_for(alias, org, "", rows)
    due = sorted((r for r in rows if r["balance"]), key=lambda r: r["due"] or date.max)
    for r in due:
        if r["due"]:
            r["days"] = (r["due"] - today).days
    ctx = dict(
        today=today,
        finance_section="overview",
        mode=mode,
        can_write=can_edit_finance(request),
        can_contract=has_scope_permission(request, "contract", write=False),
        contracts=list(items.values()),
        due=due,
        receivable=sum(r["balance"] for r in due if r["kind"] == "claim"),
        payable=sum(r["balance"] for r in due if r["kind"] == "payment"),
    )
    if mode == "profit":
        ctx["ready"], _ = cost_report(alias, items, org)
    elif mode == "overview":
        months = movements(
            alias, org, today, 12 if request.GET.get("months") == "12" else 6
        )
        ctx.update(months=months, current=months[-1])
        ctx["contracts"].sort(key=lambda c: c["remaining"], reverse=True)
    elif mode not in ("schedule", "people"):
        raise Http404
    return render(request, "geoflow_ops/finance/overview.html", ctx)
