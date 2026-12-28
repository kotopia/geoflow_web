from datetime import date
from io import BytesIO
from unittest.mock import patch, MagicMock

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.template.loader import get_template
from django.test import SimpleTestCase
from openpyxl import Workbook, load_workbook

from . import finance_clobe as view
from .services import clobe
from .test_finance_permissions import request_for


def invoice():
    book = Workbook()
    sheet = book.active
    sheet.title = "전체"
    sheet.append(
        "내_사업자번호 매출_매입_유형 작성일자 발급일자 대표_품목 합계금액 공급가액 세액 수정_여부 거래처_사업자등록번호 거래처_상호 비고".replace(
            " ", "|"
        )
        .replace("_", " ")
        .split("|")
    )
    sheet.append(
        [
            "111-11-11111",
            "매출",
            "2026-12-01",
            "2026-12-02",
            "용역",
            110,
            100,
            10,
            None,
            "2222222222",
            "테스트",
            "",
        ]
    )
    stream = BytesIO()
    book.save(stream)
    return ContentFile(stream.getvalue())


class ClobeTest(SimpleTestCase):
    def test_company(self):
        with self.assertRaises(ValueError):
            clobe.parse(invoice(), False, "company", "0000000000", {})
        with self.assertRaises(ValueError):
            clobe.parse(ContentFile(b"bad"), False, "company", "1111111111", {})

    def test_duplicates(self):
        records = clobe.parse(invoice(), False, "company", "1111111111", {})
        cur = MagicMock()
        types = {s: s for s in ("issued", "sales", "purchase", "cancelled")}
        for fp in (records[0]["payload"]["fingerprint"], None):
            cur.fetchall.side_effect = [
                [
                    (
                        "uid",
                        fp,
                        date(2026, 12, 1),
                        "sales",
                        110,
                        False,
                        None,
                        "용역",
                        False,
                    )
                ],
                [],
            ]
            item = records[0].copy()
            view.inspect_records(cur, "company", [item], types)
            self.assertFalse(item["selectable"])
            self.assertEqual(bool(item.get("existing")), bool(fp))

    def test_matching(self):
        rows = clobe.parse(invoice(), False, "company", "1111111111", {})
        tx = dict(proof="세 [26-12-01] 용역", amount=110, incoming=True)
        banks = [tx, dict(tx, incoming=False), dict(tx, amount=10)]
        clobe.match_proofs(rows, banks, [])
        self.assertEqual([x.get("match") for x in banks], ["i2", None, None])
        clobe.match_proofs(rows, [tx], [dict(rows[0], existing="other")])
        self.assertEqual(tx["proof_state"], "복수 후보")

    def test_permissions(self):
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            for req in (request_for(), request_for({"finance.view"}, method="post")):
                with self.assertRaises(PermissionDenied):
                    view.clobe_finance(req)

    def test_template_and_literal(self):
        get_template("geoflow_ops/finance/clobe.html")
        self.assertEqual(sum(map(len, clobe.ACCOUNT_GROUPS.values())), 73)
        result = view.workbook(
            [], [dict(name="=2+2", group="분류", mapped="계정")], "회사"
        )
        book = load_workbook(BytesIO(result.content))
        self.assertEqual(book["계정 연결"]["C2"].data_type, "s")

    def test_readback(self):
        cur = MagicMock()
        cur.fetchall.return_value = []
        row = dict(
            id="uid",
            direction="in",
            category_code="x",
            code=None,
            title=None,
            office_common=True,
            source_at=True,
            split=False,
            partner="",
            bank_label="매출",
            group_label="사무실 공통",
            evidence="증빙",
        )
        with patch.object(view, "rows", return_value=[row]):

            def state():
                return view.ledger(
                    cur,
                    "org",
                    None,
                    None,
                    {"in": "in", "out": "out"},
                    [dict(code="x", mapped="매출")],
                )[0]["state"]

            self.assertEqual(state(), "정산 검토")
            row.update(evidence="")
            self.assertEqual(state(), "표기 일치")
            row.update(bank_label="기타")
            self.assertEqual(state(), "등록 대기")
