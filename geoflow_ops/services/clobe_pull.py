"""Read a complete Clobe window before posting any records to one tenant."""

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import clobe, clobe_mcp as mcp

KST = ZoneInfo("Asia/Seoul")


def fetch(query, biz, first, last, expected=None):
    companies = query("get_my_context", {})["companies"]
    ids = [c["companyId"] for c in companies if clobe.digits(c["businessRegNo"]) == biz]
    if (
        len(biz) != 10
        or len(ids) != 1
        or not ids[0]
        or (expected and ids[0] != expected)
    ):
        raise mcp.Unavailable
    company = ids[0]
    result = []
    while first <= last:
        end = min(first + timedelta(days=27), last)
        for kind in ("SALES", "PURCHASE", None):
            for row in mcp.pages(query, company, first, end, kind):
                if kind and row["type"] != kind:
                    raise mcp.Unavailable
                result.append((kind or "bank", row))
        first = end + timedelta(days=1)
    return company, result


def local_time(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone(KST).replace(tzinfo=None) if dt.tzinfo else dt


def identity(kind, row):
    if kind == "bank":
        account, txn = row["accountId"], row["transactionId"]
        if any(type(v) is not int or v <= 0 for v in (account, txn)):
            raise ValueError
        return f"{account}/{txn}"
    return str(row.get("id") or "").strip()


def normalize(kind, r, org, biz, accounts):
    bank = kind == "bank"
    if bank:
        number = str(r["accountNumber"])
        if (
            not number.replace("-", "").replace(" ", "").isdigit()
            or r["afterBalance"] is None
        ):
            raise ValueError
        plus, minus = r["inAmount"], r["outAmount"]
        row = {
            "계좌번호": number,
            "거래일시": str(local_time(r["transactionAt"])),
            "입금": plus,
            "출금": minus,
            "거래후잔액": r["afterBalance"],
            "라벨 입금": plus,
            "라벨 출금": minus,
            "거래자명": r.get("transactionName"),
            "적요": r.get("transactionDescription"),
            "통합 적요": "",
            "메모": r.get("memo"),
            "계정 라벨": r.get("category"),
            "거래처 라벨": r.get("businessEntityName"),
            "그룹 라벨": r.get("groupLabelPath"),
            "증빙 연결": "",
            "은행": r.get("bankName"),
        }
    else:
        sales = kind == "SALES"
        own, other = ("supplier", "contractor") if sales else ("contractor", "supplier")
        if clobe.digits(r[own + "RegNumber"]) != biz or not r["id"]:
            raise ValueError
        if any(r[k] is None for k in ("totalAmount", "supplyValue", "taxAmount")):
            raise ValueError
        title = r.get("repItems") or r.get("itemSummary") or ""
        if not isinstance(title, str):
            title = (
                r.get("itemSummary") if isinstance(r.get("itemSummary"), str) else ""
            )
        row = {
            "내 사업자번호": biz,
            "매출 매입 유형": "매출" if sales else "매입",
            "작성일자": str(local_time(r["reportingDate"]).date()),
            "발급일자": str(local_time(r["issueDate"]).date()),
            "거래처 사업자등록번호": r[other + "RegNumber"],
            "거래처 상호": r[other + "CompanyName"],
            "대표 품목": title,
            "합계금액": r["totalAmount"],
            "공급가액": r["supplyValue"],
            "세액": r["taxAmount"],
            "비고": r.get("note"),
            "수정 여부": (
                "수정"
                if r.get("isModified")
                or any(
                    s in str(r.get("invoiceKind", "")).upper()
                    for s in ("수정", "MODIF", "CORRECT", "CANCEL", "취소")
                )
                else ""
            ),
        }
    (item,) = clobe.parse_rows([row], "", bank, org, biz, accounts)
    if not bank and re.fullmatch(r"[0-9]{8}-?[0-9]{8}-?[a-zA-Z0-9]{8}", str(r["id"])):
        item["payload"]["approval_no"] = str(r["id"])
    item.update(remote=identity(kind, r), kind=kind, raw=r)
    return item


def hold(report, reason):
    report["review"] += 1
    report[reason] += 1


def prepare(records, org, biz, accounts, first, last, report):
    pending = defaultdict(list)
    for kind, raw in records:
        try:
            item = normalize(kind, raw, org, biz, accounts)
            if item["warning"]:
                hold(report, "source")
                continue
            if (
                not item["remote"]
                or not first <= date.fromisoformat(item["day"]) <= last
            ):
                raise ValueError
            pending[kind, item["remote"]].append(item)
        except (TypeError, KeyError, ValueError, OverflowError):
            hold(report, "source")
    items = []
    for group in pending.values():
        first_item = group[0]
        if len(group) > 1 and (
            not first_item["bank"]
            or any(x["payload"] != first_item["payload"] for x in group)
        ):
            hold(report, "source")
            continue
        first_item["labels"] = [x["raw"] for x in group]
        items.append(first_item)
    freq = Counter(x["payload"]["fingerprint"] for x in items)
    for i, item in enumerate(items):
        item["index"] = str(i)
        if freq[item["payload"]["fingerprint"]] > 1:
            item["warning"] = "동일 지문"
    return items


def pairs(invoice, banks):
    """Require an explicit transaction reference and reconcile the full mapped sum."""
    raw = invoice["raw"]
    matches = raw.get("matchedTransactions") or []
    count = raw.get("matchedCount")
    if count == 0 and not matches:
        if (
            raw.get("unmappedAmount") is not None
            and clobe.money(raw["unmappedAmount"]) != invoice["amount"]
        ):
            raise ValueError
        return []
    if (
        not isinstance(matches, list)
        or not matches
        or len(matches) != count
        or raw.get("unmappedAmount") is None
    ):
        raise ValueError
    remaining = clobe.money(raw["unmappedAmount"])
    if not 0 <= remaining < invoice["amount"]:
        raise ValueError
    result = {}
    for match in matches:
        if not isinstance(match, dict):
            raise ValueError
        tid = match.get("transactionId", match.get("bankTransactionId"))
        candidates = [
            b
            for b in banks.get(str(tid), [])
            if b["incoming"] == invoice["incoming"]
            and str(match.get("accountId", b["raw"]["accountId"]))
            == str(b["raw"]["accountId"])
        ]
        if len(candidates) != 1:
            raise ValueError
        bank = candidates[0]
        labels = [
            l
            for l in bank["labels"]
            if str(l.get("linkedTaxInvoiceId")) == invoice["remote"]
            and l.get("linkedTaxInvoiceType") in (None, invoice["kind"])
        ]
        if not labels and any(l.get("linkedTaxInvoiceId") for l in bank["labels"]):
            raise ValueError
        amount = next(
            (
                match[k]
                for k in ("matchedAmount", "mappedAmount", "linkAmount", "amount")
                if match.get(k) is not None
            ),
            None,
        )
        if amount is None and len(labels) == 1:
            amount = labels[0].get("labelAmount")
        value = clobe.money(amount)
        if (
            len(labels) == 1
            and labels[0].get("labelAmount") is not None
            and clobe.money(labels[0]["labelAmount"]) != value
        ):
            raise ValueError
        if not 0 < value <= bank["amount"] or bank["remote"] in result:
            raise ValueError
        result[bank["remote"]] = (bank, value)
    if sum(v for _, v in result.values()) != invoice["amount"] - remaining:
        raise ValueError
    return list(result.values())
