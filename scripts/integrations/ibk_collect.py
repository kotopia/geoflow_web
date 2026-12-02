"""Local IBK quick inquiry for a single registered corporate account (Windows)."""
import argparse
import getpass
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from ibk_transactions import write_workbook

URL = "https://kiup.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp"
SERVICE = "GeoFlow.IBK.QuickInquiry"
COLUMNS = {"TRN_YMD": "거래일시", "TRN_AMT1": "출금금액", "TRN_AMT2": "입금금액",
           "AFTR_BAL": "잔액", "TRN_SMR": "거래내용", "GEAR_ACN": "상대계좌번호",
           "TRN_BNCD": "상대은행", "CMS_NO": "CMS코드", "BNPR_CON": "거래구분",
           "OBC1_AMT": "미결제(수표/어음)"}


def check_credentials(account, pin, business):
    if not (re.fullmatch(r"(?:[0-9]{10,11}|[0-9]{14})", account)
            and re.fullmatch(r"[0-9]{4}", pin) and re.fullmatch(r"[0-9]{7}", business)):
        raise ValueError("입력 자릿수를 확인하세요.")


def collect(page, account, pin, business):
    def restrict(route):
        url = urlsplit(route.request.url)
        if url.scheme == "https" and url.hostname in {"kiup.ibk.co.kr", "www.ibk.co.kr"}:
            route.continue_()
        else:
            route.abort()

    page.context.route("**/*", restrict)
    page.goto(URL, wait_until="domcontentloaded")
    if page.url != URL:
        raise ValueError("IBK 거래내역 조회 주소를 확인하세요.")
    for selector, value in [("#in_cus_acn", account), ("#acnt_pwd", pin), ("#rnno", business)]:
        page.locator(selector).fill(value)
    page.get_by_role("link", name="1개월", exact=True).click()
    page.get_by_role("link", name="일괄조회", exact=True).click()
    page.locator("#spn_cus_acn_4:visible").wait_for(timeout=90000)
    result_account = page.locator("#spn_cus_acn_4").inner_text()
    if re.sub(r"[-\s]", "", result_account) != account:
        raise ValueError("조회 결과 계좌를 확인할 수 없습니다.")
    page.wait_for_function("""() => {
        const grid = window.grid_area_Sheet;
        return document.querySelector('#W_SRVR_DATA_DLPR_EN')?.value === 'N'
          && document.querySelector('#btn_def')?.offsetWidth
          && grid && grid.RowCount() > 0;
    }""", timeout=60000)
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
    return [list(COLUMNS.values()), *rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["register", "collect"])
    parser.add_argument("--output", type=Path, default=Path.home() / "GeoFlow-IBK")
    args = parser.parse_args()
    from keyring.backends.Windows import WinVaultKeyring
    vault = WinVaultKeyring()
    if args.action == "register":
        if not sys.stdin.isatty():
            raise ValueError("로컬 터미널에서 등록하세요.")
        values = [getpass.getpass(label) for label in
                  ("주거래 계좌번호(숫자): ", "계좌 비밀번호 4자리: ", "사업자번호 뒤 7자리: ")]
        check_credentials(*values)
        vault.set_password(SERVICE, "primary", json.dumps(values))
        print("Windows 자격 증명 관리자에 등록했습니다.")
        return
    stored = vault.get_password(SERVICE, "primary")
    if not stored:
        raise ValueError("이 Windows 사용자로 먼저 register를 실행하세요.")
    values = json.loads(stored)
    check_credentials(*values)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        page = browser.new_page(service_workers="block")
        rows = collect(page, *values)
        browser.close()
    args.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.output) as staging:
        temp = Path(staging) / "result.xlsx"
        write_workbook(rows, temp)
        filename = datetime.now().strftime("IBK-%Y%m%d-%H%M%S-%f.xlsx")
        os.rename(temp, args.output / filename)
    print(f"거래내역 {len(rows) - 1}건 수집 완료")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("수집 또는 등록 실패. 등록정보, Edge, 조회 결과 및 은행 보안 안내를 확인하세요.")
