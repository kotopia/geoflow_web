"""Clobe exports are observations. GeoFlow owns the actual classification."""

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from xml.etree.ElementTree import ParseError
from zipfile import ZipFile, BadZipFile

from openpyxl import load_workbook


def digits(value):
    return re.sub(r"[^0-9]", "", str(value or ""))


def key(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def money(value):
    try:
        n = Decimal(str(value or 0).replace(",", ""))
        if n.is_finite() and abs(n) < 10**18 and n == int(n):
            return int(n)
    except InvalidOperation:
        pass
    raise ValueError("원 단위 금액을 확인하세요.")


def read_book(file, bank):
    if file.size > 8 * 1024**2:
        raise ValueError("파일별 8MB 이내로 기간을 나누세요.")
    try:
        with ZipFile(file) as z:
            if sum(x.file_size for x in z.infolist()) > 40 * 1024**2:
                raise ValueError
        wb = load_workbook(file, read_only=True, data_only=True, keep_links=False)
        try:
            ws = wb[
                (
                    ("통합 라벨링 내역" if "통합 라벨링 내역" in wb else "통합")
                    if bank
                    else "전체"
                )
            ]
            if (
                not ws.max_row
                or ws.max_row > 3001
                or not ws.max_column
                or ws.max_column > 80
            ):
                raise ValueError
            data = iter(ws.values)
            names = next(data)
            if len(set(names)) != len(names):
                raise ValueError
            stamp = None
            if bank:
                meta = wb["메타정보"]
                stamp = datetime.fromisoformat(
                    str(
                        dict(meta.iter_rows(max_row=30, max_col=2, values_only=True))[
                            "다운로드 일시"
                        ]
                    )
                )
            return [dict(zip(names, row)) for row in data if any(row)], str(stamp)
        finally:
            wb.close()
    except (
        ParseError,
        SyntaxError,
        IndexError,
        RuntimeError,
        BadZipFile,
        KeyError,
        ValueError,
        StopIteration,
        TypeError,
        OSError,
    ) as exc:
        raise ValueError(
            "클로브 원본 엑셀과 시트명, 행 수(최대 3,000건)를 확인하세요."
        ) from exc


def parse(file, bank, org, biz, accounts):
    data, stamp = read_book(file, bank)
    return parse_rows(data, stamp, bank, org, biz, accounts)


def parse_rows(data, stamp, bank, org, biz, accounts):
    result = []
    for line, r in enumerate(data, 2):

        def val(k):
            return str(r[k] or "").strip()

        try:
            warning = ""
            if bank:
                account = accounts.get(digits(val("계좌번호")), [])
                if len(account) != 1:
                    warning = "계좌 미등록 또는 중복"
                aid = account[0] if len(account) == 1 else ""
                plus, minus = money(r["입금"]), money(r["출금"])
                if min(plus, minus) < 0 or bool(plus) == bool(minus):
                    raise ValueError
                moment = datetime.fromisoformat(val("거래일시"))
                day = moment.date().isoformat()
                amount = plus or minus
                incoming = bool(plus)
                if (plus, minus) != (money(r["라벨 입금"]), money(r["라벨 출금"])):
                    warning = "라벨 분할 확인 필요"
                fp = key(
                    org, "bank", aid, str(moment), plus, minus, money(r["거래후잔액"])
                )
                text = val("통합 적요") or val("적요")
                p = dict(
                    account_id=aid,
                    transaction_date=day,
                    amount=amount,
                    description=text[:500],
                    source_partner_name=val("거래자명")[:255],
                    memo=str(r["메모"] or ""),
                )
                try:
                    tags = memo_codes(p["memo"])
                    p["memo"] = (
                        TAG.sub("", p["memo"], count=1).removeprefix(" ")
                        if tags
                        else p["memo"]
                    )
                    hint = ", ".join(tags)
                except ValueError as exc:
                    tags = []
                    hint = str(exc)
                extra = dict(
                    source_memo=str(r["메모"] or ""),
                    tags=tags,
                    tag_hint=hint,
                    account_key=key(org, digits(val("계좌번호"))),
                    label=val("계정 라벨"),
                    party=val("거래처 라벨"),
                    group=val("그룹 라벨"),
                    proof=val("증빙 연결"),
                    stamp=stamp,
                    moment=str(moment),
                    account=val("은행") + " · " + digits(val("계좌번호"))[-4:],
                )
            else:
                if len(biz) != 10 or digits(val("내 사업자번호")) != biz:
                    raise ValueError("선택 회사의 사업자번호와 계산서가 다릅니다.")
                kind = val("매출 매입 유형")
                if kind not in ("매출", "매입"):
                    raise ValueError
                incoming = kind == "매출"
                day = datetime.fromisoformat(val("작성일자")).date().isoformat()
                issued = datetime.fromisoformat(val("발급일자")).date().isoformat()
                text = val("대표 품목")
                amount = money(r["합계금액"])
                supply, vat = money(r["공급가액"]), money(r["세액"])
                if supply + vat != amount:
                    raise ValueError
                if val("수정 여부") or amount <= 0:
                    warning = "수정·음수 원본 검토"
                other = digits(val("거래처 사업자등록번호"))
                fp = key(
                    org,
                    "invoice",
                    day,
                    issued,
                    kind,
                    other,
                    text,
                    amount,
                    supply,
                    vat,
                    val("수정 여부"),
                )
                p = dict(
                    written_date=day,
                    issued_date=issued,
                    total_amount=amount,
                    supply_amount=supply,
                    vat_amount=vat,
                    source_partner_name=val("거래처 상호")[:255],
                    source_partner_biz_no=other,
                    source_item_name=text,
                    source_note=val("비고"),
                )
                extra = {}
            p.update(fingerprint=fp, my_org_unit_id=org)
            result.append(
                dict(
                    index=("b" if bank else "i") + str(line),
                    line=line,
                    day=day,
                    bank=bank,
                    incoming=incoming,
                    amount=amount,
                    text=text,
                    warning=warning,
                    payload=p,
                    **extra,
                )
            )
        except (KeyError, ValueError, OverflowError) as exc:
            raise ValueError(
                f"{'통합' if bank else '전체'} 시트 {line}행의 열 이름·회사·날짜·금액을 확인하세요."
            ) from exc
    seen = Counter(a["payload"]["fingerprint"] for a in result)
    for a in result:
        if seen[a["payload"]["fingerprint"]] > 1:
            a["warning"] = "동일 원본 여러 행 · 분할 확인"
    return result


def proof(day, title):
    return f"세 [{str(day)[2:]}] {title}".strip()


def match_proofs(invoices, banks, prior):
    index = defaultdict(dict)
    for a in invoices + prior:
        if a["text"]:
            index[(proof(a["day"], a["text"]), a["incoming"], a["amount"])][
                a.get("existing") or a["index"]
            ] = a
    for row in banks:
        if not row["proof"]:
            continue
        found = index[(row["proof"], row["incoming"], row["amount"])]
        if len(found) == 1:
            hit = next(iter(found.values()))
            row["match"] = hit.get("index") or "기존"
            row["match_id"] = hit.get("existing")
            row["proof_state"] = "수정·중복 검토" if hit.get("warning") else "일치 후보"
        else:
            row["proof_state"] = "복수 후보" if found else "기간·금액 확인"


def recommend(row, contracts):
    text = re.sub(r"\s", "", row.get("proof") or row["text"])
    party = row["payload"].get("partner_id")
    choices = []
    tokens = set(re.findall(r"[가-힣a-zA-Z0-9]{3,}", row.get("proof") or row["text"]))
    for c in contracts:
        name = re.sub(r"\s", "", c["name"])
        exact = len(name) >= 5 and (name in text or (len(text) >= 5 and text in name))
        same = bool(party and party == c["client_id"])
        common = len(
            tokens.intersection(re.findall(r"[가-힣a-zA-Z0-9]{3,}", c["name"]))
        )
        if c.get("code") in row.get("tags", []) and c["code"] != "COMMON":
            choices.append((1000, c))
        elif exact or same or common:
            choices.append((100 * exact + 30 * same + min(common, 10), c))
    return [c for _, c in sorted(choices, key=lambda p: -p[0])[:5]]


ACCOUNT_GROUPS = {
    "매출": ["매출"],
    "영업외수익": [
        "이자수익",
        "정부지원금",
        "세금 환급",
        "잡이익",
        "외환차익",
        "유형자산처분이익",
        "무형자산처분이익",
        "금융자산처분이익",
    ],
    "매출원가": ["매출원가"],
    "판매비와관리비": [
        "급여",
        "상여",
        "퇴직급여",
        "잡급",
        "복리후생비",
        "보험료",
        "지급수수료",
        "광고선전비",
        "교육훈련비",
        "차량유지비",
        "도서인쇄비",
        "업무추진비",
        "임차료",
        "통신비",
        "운반비",
        "세금과공과",
        "소모품비",
        "수도광열비",
        "수선비",
        "경상개발비",
        "여비교통비",
        "견본품비",
        "판매수수료",
        "외주용역비",
        "전력비",
        "보관료",
        "수출제비용",
        "기타판매비와관리비",
    ],
    "영업외비용": [
        "기부금",
        "정부지원금 지출",
        "잡손실",
        "이자비용",
        "외환차손",
        "유형자산처분손실",
        "무형자산처분손실",
        "금융자산처분손실",
    ],
    "법인카드 대금": ["신용카드 대금"],
    "대출": [
        "차입금",
        "사채",
        "주주/임원/직원 차입금",
        "회전대출/팩토링",
        "차입금 상환",
        "사채 상환",
        "주주/임원/직원 차입금 상환",
        "회전대출/팩토링 상환",
    ],
    "투자": ["투자금", "투자금 반환"],
    "배당금": ["배당금 수취", "배당금 지급"],
    "예수금": ["예수금 수취", "예수금 반환"],
    "자산 처분": ["유형자산 처분", "무형자산 처분", "금융자산 처분"],
    "대여금": ["대여금 회수", "대여금 지급"],
    "보증금": ["보증금 수취", "보증금 지급"],
    "자산 취득": ["유형자산 취득", "무형자산 취득", "금융자산 취득"],
    "내부 자금이동": ["계좌간 입금", "계좌간 출금"],
}

# Reserve only a single leading tag. Never reinterpret arbitrary user text as a tag.
CODE = re.compile(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣_.-]{0,79}")
TAG = re.compile(r"^\[GF:([^\]]+)\](?=\s|$)")


def memo_codes(memo):
    if memo is None:
        raise ValueError("원문 미확인")
    if not re.search(r"\[\s*GF\s*:", memo, re.I):
        return []
    hit = TAG.match(memo)
    if not hit or len(re.findall(r"\[\s*GF\s*:", memo, re.I)) != 1:
        raise ValueError("태그 위치·중복 확인")
    codes = hit[1].split(",")
    if not all(CODE.fullmatch(c) for c in codes) or len(set(codes)) != len(codes):
        raise ValueError("계약코드 확인")
    return codes


def contract_memo(memo, codes):
    current = memo_codes(memo)
    if not codes or not all(c and CODE.fullmatch(c) for c in codes):
        raise ValueError("귀속 확인")
    if set(current) == set(codes):
        return memo
    tag = "[GF:" + ",".join(dict.fromkeys(codes)) + "]"
    if current:
        return tag + memo[TAG.match(memo).end() :]
    return tag + (" " + memo if memo else "")


def plan_memo(row):
    codes = (
        row.get("parts")
        if row["split"]
        else ["COMMON" if row["office_common"] else row["code"]]
    )
    row["contract_codes"] = ", ".join(c or "?" for c in codes or [])
    row["tag_only"] = ""
    row["proposed"] = ""
    row["original_codes"] = ""
    source = row.get("source_memo")
    try:
        if source is None:
            row["tag_only"] = contract_memo("", codes)
        current = memo_codes(source)
        row["original_codes"] = ", ".join(current)
        value = contract_memo(source, codes)
        row["proposed"] = value
        row["memo_state"] = (
            "일치" if value == source else "변경 검토" if current else "추가 대기"
        )
    except ValueError as exc:
        row["memo_state"] = str(exc)


def suggest_invoices(invoices, banks):
    """Unlinked candidates inside one company upload. Never auto-pair from name alone."""
    lookup = defaultdict(list)

    def norm(text):
        return "".join(text.split()).casefold()

    for x in invoices:
        name = norm(x["payload"]["source_partner_name"])
        if name and not x["warning"]:
            lookup[(x["incoming"], x["amount"], name)].append(x["index"])
    for x in banks:
        if x["warning"] or x["proof"]:
            continue
        name = norm(x["payload"]["source_partner_name"])
        if name and name == norm(x["text"]):
            matches = lookup[(x["incoming"], x["amount"], name)]
            if len(matches) == 1:
                x["suggestion"] = matches[0]
