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
    if (
        not bank
        and item["warning"] == "수정·음수 원본 검토"
        and item["amount"] != 0
        and str(r["id"]).strip()
    ):
        # Keep the signed original as a separate source, never reverse another row.
        item["warning"] = ""
    item.update(remote=identity(kind, r), kind=kind, raw=r)
    return item


class Review(ValueError):
    """Only constant, non-identifying reasons may enter the company report."""


def ticket(kind, raw):
    return clobe.key(
        kind,
        raw.get("accountId"),
        raw.get("transactionId") if kind == "bank" else raw.get("id"),
    )


def hold(report, reason, detail="", *, kind=None, raw=None):
    if kind and raw:
        try:
            day = (
                local_time(raw["transactionAt" if kind == "bank" else "reportingDate"])
                .date()
                .isoformat()
            )
            amount = clobe.money(
                (clobe.money(raw.get("inAmount")) or raw.get("outAmount"))
                if kind == "bank"
                else raw["totalAmount"]
            )
            title = (
                ("입금" if clobe.money(raw.get("inAmount")) else "출금")
                if kind == "bank"
                else ("매출" if kind == "SALES" else "매입")
            )
            report.setdefault("pending", []).append(
                dict(
                    day=day,
                    title=title,
                    amount=amount,
                    reason=detail,
                    token=ticket(kind, raw),
                )
            )
        except (ValueError, TypeError, KeyError, OverflowError):
            pass
    if detail:
        reasons = report.setdefault("reasons", {})
        reasons[detail] = reasons.get(detail, 0) + 1

    report["review"] += 1
    report[reason] += 1


def prepare(records, org, biz, accounts, first, last, report):
    pending = defaultdict(list)
    for kind, raw in records:
        try:
            item = normalize(kind, raw, org, biz, accounts)
            if item["warning"]:
                detail = item["warning"]
                if kind == "bank":
                    detail = (
                        "등록 계좌 중복"
                        if accounts.get(clobe.digits(raw.get("accountNumber")))
                        else "활성 계좌번호 미일치"
                    )
                hold(report, "source", detail, kind=kind, raw=raw)
                continue
            if (
                not item["remote"]
                or not first <= date.fromisoformat(item["day"]) <= last
            ):
                raise ValueError
            pending[kind, item["remote"]].append(item)
        except (TypeError, KeyError, ValueError, OverflowError):
            hold(
                report,
                "source",
                "입출금 원본 형식" if kind == "bank" else "계산서 회사·일자·금액 형식",
                kind=kind,
                raw=raw,
            )
    items = []
    for group in pending.values():
        first_item = group[0]
        if len(group) > 1 and (
            not first_item["bank"]
            or any(x["payload"] != first_item["payload"] for x in group)
        ):
            hold(
                report,
                "source",
                "원본 ID 중복 또는 분할 불일치",
                kind=first_item["kind"],
                raw=first_item["raw"],
            )
            continue
        first_item["labels"] = [x["raw"] for x in group]
        items.append(first_item)
    freq = Counter(x["payload"]["fingerprint"] for x in items)
    for i, item in enumerate(items):
        item["index"] = str(i)
        if freq[item["payload"]["fingerprint"]] > 1:
            item["warning"] = "동일 지문"
    return items


def allocation(value, incoming):
    n = clobe.money(value)
    return n if incoming else abs(n)


def pairs(invoice, banks):
    """Require an explicit transaction reference and reconcile the full mapped sum."""
    raw = invoice["raw"]
    matches = raw.get("matchedTransactions") or []
    count = raw.get("matchedCount")
    if (
        count is None
        and not matches
        and raw.get("unmappedAmount") is not None
        and clobe.money(raw["unmappedAmount"]) == invoice["amount"]
    ):
        return []
    if count == 0 and not matches:
        if invoice["amount"] < 0 and clobe.money(raw.get("unmappedAmount")) in (
            invoice["amount"],
            0,
        ):
            return []
        if (
            raw.get("unmappedAmount") is not None
            and clobe.money(raw["unmappedAmount"]) != invoice["amount"]
        ):
            raise Review("연결 0건과 잔액 불일치")
        return []
    if (
        not isinstance(matches, list)
        or not matches
        or len(matches) != count
        or raw.get("unmappedAmount") is None
    ):
        raise Review("정산 명세·건수·잔액 누락 또는 불일치")
    remaining = clobe.money(raw["unmappedAmount"])
    if not 0 <= remaining < invoice["amount"]:
        raise Review("계산서 미정산 잔액 범위")
    result = {}
    for match in matches:
        if not isinstance(match, dict):
            raise Review("정산 상세 형식")
        tid = match.get("transactionId") or match.get("bankTransactionId")
        candidates = [
            b
            for b in banks.get(str(tid), [])
            if b["incoming"] == invoice["incoming"]
            and str(match.get("accountId", b["raw"]["accountId"]))
            == str(b["raw"]["accountId"])
        ]
        if len(candidates) != 1:
            raise Review(
                "정산 거래 ID 누락"
                if not tid
                else (
                    "정산 거래 미수집"
                    if not banks.get(str(tid))
                    else "정산 방향·계좌 불일치 또는 중복"
                )
            )
        bank = candidates[0]
        labels = [
            l
            for l in bank["labels"]
            if str(l.get("linkedTaxInvoiceId")) == invoice["remote"]
            and l.get("linkedTaxInvoiceType") in (None, invoice["kind"])
        ]
        if not labels and any(l.get("linkedTaxInvoiceId") for l in bank["labels"]):
            raise Review("입출금의 연결 계산서 불일치")
        amount = next(
            (
                match[k]
                for k in ("matchedAmount", "mappedAmount", "linkAmount", "amount")
                if match.get(k) is not None
            ),
            None,
        )
        if len(labels) > 1 and not all(
            l.get("labelAmount") is not None for l in labels
        ):
            raise Review("분할 라벨 금액 누락")
        if labels and all(l.get("labelAmount") is not None for l in labels):
            if len({clobe.money(l["labelAmount"]) < 0 for l in labels}) > 1:
                raise Review("분할 라벨 부호 혼재")
            parts = [allocation(l["labelAmount"], invoice["incoming"]) for l in labels]
            if any(v <= 0 for v in parts) or (
                len(parts) > 1
                and (
                    not all(l.get("labelId") for l in labels)
                    or len({l["labelId"] for l in labels}) != len(parts)
                )
            ):
                raise Review("분할 라벨 금액·ID 확인")
            if amount is None:
                amount = sum(parts)
            if allocation(amount, invoice["incoming"]) != sum(parts):
                raise Review("라벨 배분액 차이")
        if amount is None:
            raise Review("연결 금액 누락")
        value = allocation(amount, invoice["incoming"])
        if not 0 < value <= bank["amount"] or bank["remote"] in result:
            raise Review("연결금액 범위 또는 거래 반복")
        result[bank["remote"]] = (bank, value)
    if sum(v for _, v in result.values()) != invoice["amount"] - remaining:
        raise Review("연결 합계와 잔액 불일치")
    return list(result.values())
