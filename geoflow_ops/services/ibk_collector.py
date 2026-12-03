"""Server-side IBK corporate quick inquiry through the bank's visible controls."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit
from uuid import uuid4

URL = "https://kiup.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp"
COLUMNS = {"TRN_YMD": "거래일시", "TRN_AMT1": "출금금액", "TRN_AMT2": "입금금액",
           "AFTR_BAL": "잔액", "TRN_SMR": "거래내용", "GEAR_ACN": "상대계좌번호",
           "TRN_BNCD": "상대은행", "CMS_NO": "CMS코드", "BNPR_CON": "거래구분",
           "OBC1_AMT": "미결제(수표/어음)"}


def check_credentials(account, pin, business):
    if not (re.fullmatch(r"(?:[0-9]{10,11}|[0-9]{14})", account)
            and re.fullmatch(r"[0-9]{4}", pin) and re.fullmatch(r"[0-9]{7}", business)):
        raise ValueError("입력 자릿수를 확인하세요.")


class InquiryFailure(Exception):
    """Only predefined messages may be persisted in collection status."""


@contextmanager
def inquiry_stage(message):
    try:
        yield
    except InquiryFailure:
        raise
    except Exception:
        raise InquiryFailure(message) from None


def rejection_status(message):
    if re.search(r"비밀번호.{0,20}(오류|불일치|틀|상이)", message):
        return "IBK 응답 · 비밀번호 확인 필요"
    if re.search(r"사업자.{0,20}(오류|불일치|틀|상이)", message):
        return "IBK 응답 · 사업자번호 확인 필요"
    if "빠른조회" in message and any(word in message for word in ("미등록", "미신청")):
        return "IBK 응답 · 빠른조회 등록 확인 필요"
    return "IBK 응답 · 은행 오류 안내"


# The bank client discovers its local NOS endpoint on these loopback ports.
NOS_ENDPOINTS = frozenset(f"127.0.0.1:{port}" for port in range(14440, 14450))


@contextmanager
def inquiry_form(page, *, agent=False):
    blocked = None
    nos_ready = False

    def is_nos_response(response):
        address = urlsplit(response.url)
        return (address.scheme == "https" and address.netloc in NOS_ENDPOINTS
                and response.request.method in {"GET", "POST"} and response.ok)

    def observe_nos(response):
        nonlocal nos_ready
        if is_nos_response(response):
            nos_ready = True

    def check_dialog():
        if blocked:
            raise InquiryFailure(blocked)

    def dismiss_dialog(dialog):
        nonlocal blocked
        message = dialog.message.lower()
        if "설치" in message and ("agent" in message or "프로그램" in message):
            blocked = "IBK 조회 환경 · 은행 프로그램 설치 안내"
        elif blocked is None:
            blocked = "IBK 조회 중 은행 안내창 표시"
        dialog.dismiss()

    def restrict(route):
        url = urlsplit(route.request.url)
        if url.scheme == "https" and url.hostname in {"kiup.ibk.co.kr", "www.ibk.co.kr"}:
            route.continue_()
        elif (agent and url.scheme == "https" and route.request.frame.url == URL
              and ((url.netloc == "127.0.0.1:21300" and url.path == "/" and route.request.method == "GET")
                   or (url.netloc in NOS_ENDPOINTS and route.request.method in {"GET", "POST", "OPTIONS"})
                   or (url.netloc == "supdate.nprotect.net"
                       and url.path == "/nprotect/nos_service/nos.service" and route.request.method == "GET"))):
            route.continue_()
        else:
            route.abort()

    script_network_changed = False

    def watch_script(request):
        nonlocal script_network_changed
        url = urlsplit(request.url)
        if (url.hostname == "kiup.ibk.co.kr" and request.resource_type == "script"
                and request.failure == "net::ERR_NETWORK_CHANGED"):
            script_network_changed = True

    if agent:
        page.on("requestfailed", watch_script)
        page.on("response", observe_nos)
    page.context.route("**/*", restrict)
    page.on("dialog", dismiss_dialog)
    try:
        with inquiry_stage("IBK 조회 화면 열기 실패"):
            try:
                page.goto(URL, wait_until="commit")
            except Exception as exc:
                if not agent or not any(code in str(exc) for code in
                                        ("net::ERR_NETWORK_CHANGED", "net::ERR_ABORTED")):
                    raise
                check_dialog()
                # Chromium can finish the original navigation after reporting a network change.
                try:
                    page.wait_for_url(URL, wait_until="commit", timeout=5000)
                except Exception:
                    check_dialog()
                    page.goto(URL, wait_until="commit")
            page.wait_for_load_state("domcontentloaded")
            if script_network_changed and page.url == URL:
                check_dialog()
                # Bank initialization depends on synchronous scripts in the public form.
                page.reload(wait_until="domcontentloaded")
            if page.url != URL:
                raise InquiryFailure("IBK 조회 화면 이동 감지")
        check_dialog()
        if agent:
            with inquiry_stage("IBK 보안 프로그램 연결 확인 실패"):
                page.wait_for_function("() => Boolean(document.querySelector('#ipinsideData')?.value)")
            check_dialog()
            with inquiry_stage("IBK 보안 프로그램 · nProtect 연결 확인 실패"):
                if not nos_ready:
                    nos_ready = is_nos_response(page.wait_for_event(
                        "response", predicate=is_nos_response, timeout=45000
                    ))
                if not nos_ready:
                    raise InquiryFailure("IBK 보안 프로그램 · nProtect 연결 확인 실패")
            check_dialog()
        yield page.locator('form[name="form1"]'), check_dialog
    finally:
        if agent:
            page.remove_listener("requestfailed", watch_script)
            page.remove_listener("response", observe_nos)
        page.remove_listener("dialog", dismiss_dialog)
        if blocked:
            raise InquiryFailure(blocked) from None


def prepare_inquiry(page, credentials=None, *, agent=False):
    with inquiry_form(page, agent=agent) as (form, check_dialog):
        for index, (selector, status) in enumerate((
            ("#in_cus_acn", "IBK 계좌번호 입력란 확인 실패"),
            ("#acnt_pwd", "IBK 비밀번호 입력란 확인 실패"),
            ("#rnno", "IBK 사업자번호 입력란 확인 실패"),
        )):
            with inquiry_stage(status):
                field = form.locator(selector)
                field.wait_for(state="visible")
                if not field.is_editable():
                    raise InquiryFailure(status)
                check_dialog()
                if credentials is not None:
                    field.fill(credentials[index])
        with inquiry_stage("IBK 조회기간 선택 실패"):
            form.locator(".tbl_txt3").get_by_text("1개월", exact=True).click()
        with inquiry_stage("IBK 일괄조회 버튼 실행 실패"):
            submit = form.locator("#btn_def").get_by_text("일괄조회", exact=True)
            check_dialog()
            submit.click(trial=credentials is None)


def collect(page, account, pin, business, *, agent=False):
    prepare_inquiry(page, (account, pin, business), agent=agent)
    with inquiry_stage("IBK 결과 계좌 또는 은행 응답 확인 시간 초과"):
        result = page.locator("#spn_cus_acn_4:visible, #n_attention2:visible")
        result.first.wait_for(timeout=90000)
        error = page.locator("#n_attention2")
        if error.is_visible():
            raise InquiryFailure(rejection_status(error.inner_text()))
    result_account = page.locator("#spn_cus_acn_4").inner_text()
    if re.sub(r"[-\s]", "", result_account) != account:
        raise InquiryFailure("IBK 조회 결과 계좌 대조 실패")
    with inquiry_stage("IBK 거래표 전체 로딩 확인 실패"):
        page.wait_for_function("""() => {
            const grid = window.grid_area_Sheet;
            return document.querySelector('#W_SRVR_DATA_DLPR_EN')?.value === 'N'
              && document.querySelector('#btn_def')?.offsetWidth
              && ((grid && grid.RowCount() > 0) ||
                  (document.querySelector('#no_data')?.offsetWidth &&
                   /거래내역이 없습니다|조회된 내역이 없습니다/.test(document.querySelector('#grid_msg')?.innerText)));
        }""", timeout=60000)
    if page.locator("#no_data").is_visible():
        return []
    with inquiry_stage("IBK 거래표 행 판독 실패"):
        rows = page.evaluate("""columns => {
            const grid = window.grid_area_Sheet;
            const rows = [];
            for (let i = grid.GetDataFirstRow(); i <= grid.GetDataLastRow(); i++) {
                if (grid.Rows[i]?.SubSumRow) continue;
                rows.push(columns.map(col => String(grid.GetCellText(i, col) ?? '')));
            }
            if (rows.length !== grid.RowCount()) throw Error('row count');
        return rows;
    }""", list(COLUMNS))
    if not rows or any(not re.match(r"^[0-9]{4}[-./]?[0-9]{2}[-./]?[0-9]{2}", row[0])
                       for row in rows):
        raise ValueError("거래일시를 확인할 수 없습니다.")
    return rows


def ledger_entries(rows, account_id, since):
    occurrences = Counter()
    for row in rows:
        stamp, debit, credit, balance, description, *_ = row
        date_match = re.match(r"^(\d{4})[-./]?(\d{2})[-./]?(\d{2})(?:\s|$)", stamp)
        if not date_match:
            raise ValueError("거래일자 형식 오류")
        day = datetime.strptime("".join(date_match.groups()), "%Y%m%d").date()
        if day < since:
            continue
        amounts = []
        for raw in (debit, credit):
            raw = raw.strip() or "0"
            if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", raw):
                raise ValueError("금액 형식 오류")
            amounts.append(int(raw.replace(",", "")))
        if bool(amounts[0]) == bool(amounts[1]):
            raise ValueError("입출금 구분 오류")
        direction = "out" if amounts[0] else "in"
        amount = sum(amounts)
        identity = json.dumps([str(account_id), stamp, direction, amount, balance, *row[4:]],
                              ensure_ascii=False, separators=(",", ":"))
        occurrences[identity] += 1
        fingerprint = sha256(f"{identity}/{occurrences[identity]}".encode()).hexdigest()
        yield day, direction, amount, description, fingerprint


class LedgerOverlap(ValueError):
    pass


def account_owner(cursor, account_id, number, lock=False):
    query = """SELECT my_org_unit_id, account_number FROM fin.accounts
               WHERE id=%s AND active AND NOT is_deleted AND currency='KRW'"""
    cursor.execute(query + (" FOR UPDATE" if lock else ""), [str(account_id)])
    row = cursor.fetchone()
    if not row or not row[0] or re.sub(r"[-\s]", "", row[1] or "") != number:
        raise ValueError("계좌 연결 확인 필요")
    return row[0]


def record_entries(cursor, account_id, owner, entries, *, apply):
    cursor.execute("""SELECT system_key, code FROM ops.settings_nodes
                      WHERE active AND system_key IN (%s,%s)""",
                   ["finance.value.transaction_type.in", "finance.value.transaction_type.out"])
    codes = {key.rsplit(".", 1)[1]: code for key, code in cursor.fetchall()}
    batch = str(uuid4())
    new = duplicate = 0
    for day, direction, amount, description, fingerprint in entries:
        kind = codes.get(direction, direction)
        cursor.execute("""SELECT 1 FROM fin.transactions
                          WHERE account_id=%s AND source_type='ibk' AND import_fingerprint=%s""",
                       [str(account_id), fingerprint])
        if cursor.fetchone():
            duplicate += 1
            continue
        cursor.execute("""SELECT 1 FROM fin.transactions WHERE account_id=%s AND NOT is_deleted
                          AND source_type <> 'ibk' AND transaction_date=%s AND transaction_type=%s
                          AND amount=%s AND COALESCE(description,'')=%s LIMIT 1""",
                       [str(account_id), day, kind, amount, description])
        if cursor.fetchone():
            raise LedgerOverlap("기존 수기·엑셀 거래와 겹칩니다. 수집 시작일을 확인하세요.")
        if apply:
            cursor.execute("""INSERT INTO fin.transactions
                (transaction_date, transaction_type, amount, account_id, my_org_unit_id,
                 description, source_type, import_fingerprint, import_batch_id, created_by)
                VALUES (%s,%s,%s,%s,%s,%s,'ibk',%s,%s,'ibk-collector')""",
                           [day, kind, amount, str(account_id), str(owner), description, fingerprint, batch])
        new += 1
    return new, duplicate
