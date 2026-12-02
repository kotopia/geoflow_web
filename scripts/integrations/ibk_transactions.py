"""Convert the transaction table in one saved IBK results page to an import workbook."""
import argparse
import re
from pathlib import Path

from lxml.html import fromstring
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell


def extract_transactions(html):
    document = fromstring(html)
    matches = []
    for table in document.xpath("descendant-or-self::table"):
        rows = [
            [cell.text_content().strip() for cell in tr.xpath("./td | ./th")]
            for tr in table.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr")
        ]
        for index, row in enumerate(rows):
            labels = {re.sub(r"\s+", "", label) for label in row}
            if not (labels & {"거래일시", "거래일자", "거래일"} and
                    labels & {"입금", "입금액", "입금금액"} and
                    labels & {"출금", "출금액", "출금금액"}):
                continue
            transactions = []
            for values in rows[index + 1:]:
                if not any(values) or values == row:
                    continue
                if len(values) != len(row):
                    raise ValueError("열 구성이 다른 행이 있습니다. IBK 원본 엑셀을 이용하세요.")
                date_index = next(i for i, label in enumerate(row)
                                  if re.sub(r"\s+", "", label) in {"거래일시", "거래일자", "거래일"})
                if not re.match(r"^\d{4}[-./]?\d{2}[-./]?\d{2}", values[date_index]):
                    raise ValueError("거래 날짜를 판독할 수 없습니다.")
                transactions.append(values)
            if transactions:
                matches.append([row, *transactions])
            break
    if len(matches) != 1:
        raise ValueError("거래내역 표 한 개가 포함된 결과 페이지를 저장하세요.")
    return matches[0]


def write_workbook(rows, path):
    book = Workbook(write_only=True)
    sheet = book.create_sheet("IBK")
    for row in rows:
        cells = []
        for value in row:
            cell = WriteOnlyCell(sheet, value=value)
            cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    with path.open("xb") as output:
        book.save(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("xlsx", type=Path)
    args = parser.parse_args()
    rows = extract_transactions(args.html.read_bytes())
    write_workbook(rows, args.xlsx)
    print(f"거래내역 {len(rows) - 1}건")


if __name__ == "__main__":
    main()
