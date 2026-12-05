"""Tenant-owned transaction categories and cash-basis annual reporting."""
from django.db import connections
from django.utils import timezone


def category_rules(alias):
    with connections[alias].cursor() as cur:
        cur.execute("""
            SELECT v.id::text, v.code, v.name, v.active, COALESCE(r.treatment,'')
              FROM ops.settings_nodes c JOIN ops.settings_nodes v ON v.parent_id=c.id
              LEFT JOIN fin.category_reporting r ON r.category_id=v.id
             WHERE c.field_ref='finance.transaction_category' AND v.node_type='value'
             ORDER BY v.ord,v.name
        """)
        return [dict(zip(("id", "code", "name", "active", "treatment"), row)) for row in cur.fetchall()]


def annual_ledger(rows, rules, year, attribution, incoming, outgoing):
    current = timezone.localdate().year
    year = int(year) if year and year.isascii() and year.isdigit() and len(year) == 4 else current
    years = sorted({current, year, *(r["date"].year for r in rows if r["date"])}, reverse=True)
    treatments = {r["code"]: r["treatment"] for r in rules}
    totals = dict(deposit=0, withdrawal=0, income=0, expense=0, excluded=0, unclassified=0, unmapped=0)
    selected = []
    for row in rows:
        scope = row["contract_id"] or ("office" if row["office_common"] else "unassigned")
        if not row["date"] or row["date"].year != year or (attribution and attribution != scope):
            continue
        amount = row["amount"]
        row["deposit"] = amount if row["type"] == incoming else None
        row["withdrawal"] = amount if row["type"] == outgoing else None
        selected.append(row)
        totals["deposit"] += row["deposit"] or 0
        totals["withdrawal"] += row["withdrawal"] or 0
        treatment = treatments.get(row["category"])
        if not row["category"]:
            totals["unclassified"] += 1
        elif not treatment or row["type"] not in (incoming, outgoing):
            totals["unmapped"] += 1
        elif treatment == "exclude":
            totals["excluded"] += 1
        else:
            net = amount if row["type"] == incoming else -amount
            totals[treatment] += net if treatment == "income" else -net
    return selected, {"year": year, "years": years, "attribution": attribution, "totals": totals}
