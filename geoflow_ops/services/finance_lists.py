"""Shared filters for the two finance source lists."""
from django.utils import timezone


def period_filter(query, rows, date_key):
    today = timezone.localdate()
    year = query.get("year", "")
    year = int(year) if len(year) == 4 and year.isascii() and year.isdigit() else today.year
    if not 1000 <= year <= 9999:
        year = today.year
    month = query.get("month", "")
    month = int(month) if month in {str(i) for i in range(1, 13)} else None
    if date_key == "written_date" and query.get("id") and rows and rows[0][date_key]:
        year, month = rows[0][date_key].year, None
    years = {today.year, year, *(r[date_key].year for r in rows if r[date_key])}
    return dict(year=year, month=month, years=sorted(years, reverse=True), months=range(1, 13))


def filter_sources(query, rows, period, *, invoice, directions):
    date_key = "written_date" if invoice else "date"
    direction = query.get("direction", "")
    state = query.get("link", "")
    search = query.get("q", "").strip().casefold()
    result = []
    for row in rows:
        date = row[date_key]
        if not date or date.year != period["year"] or (period["month"] and date.month != period["month"]):
            continue
        if direction in directions and row["type"] != directions[direction]:
            continue
        row["incoming"] = row["type"] == directions["in"]
        total = row["total"] if invoice else row.get("original_amount", row.get("amount"))
        paid = row.get("allocated") or 0
        row["link_state"] = "none" if not paid else "full" if paid == total else "partial"
        if state in ("none", "partial", "full") and state != row["link_state"]:
            continue
        if search and not any(search in str(row.get(k) or "").casefold() for k in
                              ("contract", "contract_code", "source_item_name", "partner", "approval_no", "description", "memo", "original_partner")):
            continue
        result.append(row)
    return result
