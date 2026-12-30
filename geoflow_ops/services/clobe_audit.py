"""Scope totals to the same remote IDs, counting a split transaction only once."""

from collections import Counter
from . import clobe, clobe_pull

NAMES = {
    "in": "입금",
    "out": "출금",
    "SALES": "매출",
    "PURCHASE": "매입",
    "links": "정산 연결",
}


def totals(records):
    amounts = {k: Counter(count=0, amount=0) for k in NAMES}
    seen = {}
    invalid = 0
    for kind, raw in records:
        try:
            key = (kind, clobe_pull.identity(kind, raw))
            if not key[1]:
                raise ValueError
            if kind == "bank":
                plus, minus = clobe.money(raw["inAmount"]), clobe.money(
                    raw["outAmount"]
                )
                if min(plus, minus) < 0 or bool(plus) == bool(minus):
                    raise ValueError
                direction, amount = ("in", plus) if plus else ("out", minus)
            else:
                if raw["totalAmount"] is None:
                    raise ValueError
                direction, amount = kind, clobe.money(raw["totalAmount"])
            if key in seen:
                if seen[key] != (direction, amount) or kind != "bank":
                    invalid += 1
                continue
            seen[key] = (direction, amount)
            amounts[direction]["count"] += 1
            amounts[direction]["amount"] += amount
            if kind != "bank":
                count = raw.get("matchedCount")
                left = raw.get("unmappedAmount")
                if (
                    count is None
                    and not raw.get("matchedTransactions")
                    and left is not None
                    and clobe.money(left) == amount
                ):
                    count = 0
                if type(count) != int or count < 0 or (count and left is None):
                    raise ValueError
                mapped = amount - clobe.money(left) if left is not None else 0
                if not count and amount < 0 and mapped == amount:
                    mapped = 0
                if (not count and mapped) or (count and not 0 < mapped <= amount):
                    raise ValueError
                amounts["links"]["count"] += count
                amounts["links"]["amount"] += mapped
        except (ValueError, TypeError, KeyError):
            invalid += 1
    return amounts, invalid


def compare(cur, org, records, accepted, types, verified):
    source, invalid = totals(records)
    actual = {}
    for bank, table, column, amount, directions in (
        (True, "transactions", "transaction_type", "amount", ("in", "out")),
        (False, "tax_invoices", "invoice_type", "total_amount", ("SALES", "PURCHASE")),
    ):
        ids = [x["existing"] for x in accepted if x["bank"] == bank]
        cur.execute(
            f"""SELECT {column}, count(*), sum({amount}) FROM fin.{table}
          WHERE my_org_unit_id=%s AND NOT is_deleted AND id=ANY(%s::uuid[]) GROUP BY {column}""",
            [org, ids],
        )
        grouped = {d: (n, int(v)) for d, n, v in cur.fetchall()}
        for d in directions:
            actual[d] = grouped.get(types[d.lower()], (0, 0))
        if sum(actual[d][0] for d in directions) != len(ids):
            raise ValueError("ledger count mismatch")
    cur.execute(
        """SELECT count(*),coalesce(sum(l.amount),0) FROM fin.invoice_bank_links l
        JOIN fin.transactions t ON t.id=l.transaction_id
        JOIN fin.tax_invoices i ON i.id=l.invoice_id
        WHERE i.my_org_unit_id=%s AND t.my_org_unit_id=%s AND NOT i.is_deleted AND NOT t.is_deleted
          AND i.id=ANY(%s::uuid[])""",
        [org, org, list(verified)],
    )
    actual["links"] = tuple(map(int, cur.fetchone()))
    if actual["links"] != (
        sum(n for n, v in verified.values()),
        sum(v for n, v in verified.values()),
    ):
        raise ValueError("link mismatch")
    return [
        dict(
            name=NAMES[d],
            count=s["count"],
            amount=s["amount"],
            saved=n,
            total=v,
            gap=s["amount"] - v,
            missing=s["count"] - n,
        )
        for d, s in source.items()
        for n, v in [actual[d]]
    ], invalid
