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
            source_memo="[GF:COMMON]",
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

    def test_memo_protection(self):
        for original in (
            None,
            "[GF:]",
            "x [GF:1]",
            "[GF:A] [GF:B]",
            "[gf:B]",
            "[GF:A]x",
            "[GF:A,A]",
        ):
            with self.assertRaises(ValueError):
                clobe.contract_memo(original, ["2026-011"])
        body = "  원문\n \t메모 "
        new = clobe.contract_memo(body, ["2026-011", "CT-2026-0001", "2026-011"])
        self.assertEqual(new, "[GF:2026-011,CT-2026-0001] " + body)
        self.assertEqual(clobe.contract_memo(new, ["COMMON"]), "[GF:COMMON] " + body)
        self.assertEqual(clobe.contract_memo(new, ["CT-2026-0001", "2026-011"]), new)
        row = dict(split=True, parts=["2026-003", None], source_memo="")
        clobe.plan_memo(row)
        self.assertFalse(row["proposed"])

    def test_recommend_tag(self):
        c = dict(id="1", name="다른 계약", client_id="", code="2026-004")
        self.assertEqual(
            clobe.recommend(dict(text="", payload={}, tags=[c["code"]]), [c]), [c]
        )

    def test_bank_identity(self):
        from .services import clobe_mcp as m

        item = dict(
            transactionId=12,
            accountId=1,
            transactionAt="2026-12-01T00:01:00+09:00",
            inAmount=100,
            outAmount=0,
            afterBalance=110,
            memo=None,
        )
        src = dict(
            aid="a",
            org="o",
            biz="1234567890",
            day="2026-12-01",
            amounts=(100, 0),
            fp=clobe.key("o", "bank", "a", "2026-12-01 00:01:00", 100, 0, 110),
        )
        conf = dict(company="c", accounts={"a": 1})
        context = dict(companies=[dict(companyId="c", businessRegNo=src["biz"])])

        def match(items):
            return m.bank_match(
                MagicMock(side_effect=[context, dict(items=items)]), conf, src
            )

        self.assertEqual(match([item]), item)
        for invalid in (
            [item, item],
            [dict(item, accountId=3)],
            [dict(item, afterBalance=500)],
        ):
            with self.assertRaises(m.Unavailable):
                match(invalid)
        src["biz"] = "1111111111"
        with self.assertRaises(m.Unavailable):
            match([item])

    def test_preview_no_writes(self):
        from .services import clobe_mcp as m

        query = MagicMock(
            side_effect=[
                dict(
                    items=[
                        dict(id="a", type="SALES", totalAmount=100, unmappedAmount=100)
                    ]
                ),
                dict(
                    newLinkCount=1,
                    alreadyLinkedCount=0,
                    newLinkTotal=100,
                    items=[dict(invoiceRemainingAfter=0, bankUnlinkedAfter=0)],
                ),
            ]
        )
        m.preview_link(
            query,
            "c",
            dict(labelId=5, transactionId=1, hasEvidence=False, labelAmount=100),
            dict(approval="a", amount=100, kind="SALES", day="2026-12-01"),
        )
        self.assertEqual(
            [call.args[0] for call in query.call_args_list],
            ["get_tax_invoices", "preview_tax_invoice_bank_links"],
        )

    def test_check_access(self):
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            with self.assertRaises(PermissionDenied):
                view.check_clobe(request_for({"finance.view"}, method="post"), "uid")

    def test_suggestion_never_creates_pair(self):
        inv = dict(
            incoming=True,
            amount=30,
            index="i4",
            payload=dict(source_partner_name="테스트 회사"),
            warning="",
        )
        bank = dict(inv, index="b3", proof="", text="테스트회사")
        clobe.suggest_invoices([inv], [bank])
        self.assertEqual(bank["suggestion"], "i4")
        self.assertNotIn("match", bank)
        other = dict(bank)
        del other["suggestion"]
        clobe.suggest_invoices([inv, inv], [other])
        self.assertNotIn("suggestion", other)

    def test_codex_allowlist(self):
        from .services import clobe_mcp as m
        import json
        import os
        from io import StringIO

        proc = MagicMock()
        proc.stdin = StringIO()
        proc.stdout = StringIO(
            "".join(
                json.dumps(dict(id=i, result=r)) + "\n"
                for i, r in [
                    (1, {}),
                    (3, dict(thread=dict(id="session"))),
                    (
                        4,
                        dict(
                            data=[
                                dict(
                                    name="clobe",
                                    tools=dict(
                                        get_my_context=dict(
                                            inputSchema=dict(properties=dict(input={}))
                                        )
                                    ),
                                )
                            ]
                        ),
                    ),
                    (5, dict(structuredContent=dict(companies=[]))),
                ]
            )
        )
        with patch.dict(
            os.environ,
            GEOFLOW_CLOBE_HOME=os.path.abspath("."),
            GEOFLOW_CLOBE_CLI=os.path.abspath("codex"),
        ), patch.object(m.subprocess, "Popen", return_value=proc):
            with m.session() as query:
                self.assertEqual(query("get_my_context", {}), dict(companies=[]))
                with self.assertRaises(m.Unavailable):
                    query("upsert_bank_transaction_memo", {})
                self.assertEqual(
                    json.loads(proc.stdin.getvalue().splitlines()[-1])["params"][
                        "arguments"
                    ],
                    {"input": {}},
                )


class ClobeDiagnosticTests(SimpleTestCase):
    def test_only_editor_can_check(self):
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            with self.assertRaises(PermissionDenied):
                view.diagnose_clobe(request_for({"finance.view"}, method="post"))

    def test_wrong_company_fails_before_query(self):
        with patch.object(
            view, "require_finance_access", return_value="test"
        ), patch.object(view, "_choices", return_value=([],)), patch.object(
            view, "_selected_org", return_value="unit"
        ), patch.object(
            view.clobe_mcp, "session"
        ) as session:
            response = view.diagnose_clobe(request_for(method="post"))
            self.assertEqual(response.status_code, 403)
            session.assert_not_called()

    def test_duplicate_accounts_blocked(self):
        from .services import clobe_mcp as m

        with patch.dict(
            "os.environ",
            GEOFLOW_CLOBE_BINDINGS='{"t":{"u":{"company":"c","accounts":{"a":1,"b":1}}}}',
        ):
            self.assertIsNone(m.binding("t", "u"))

    def test_read_accounts_across_pages(self):
        from .services import clobe_mcp as m

        first = {
            "categoryId": 1,
            "category1": "비용",
            "category2": "급여",
            "companyDetailedCategories": [{}],
        }
        pages = [
            dict(hasNext=True, categoryLabels=[first]),
            dict(
                hasNext=False,
                categoryLabels=[dict(first, categoryId=2, category2="보험료")],
                totalElements=2,
            ),
        ]
        query = MagicMock(side_effect=pages)
        self.assertEqual(
            m.read_categories(query, "c"), ({"비용": ["급여", "보험료"]}, 2, 2)
        )
        self.assertEqual([c.args[1]["page"] for c in query.call_args_list], [0, 1])
        with self.assertRaises(m.Unavailable):
            m.read_categories(MagicMock(side_effect=[pages[0], pages[0]]), "c")

    def test_second_process_failure_is_visible(self):
        from .services import clobe_mcp as m
        from contextlib import nullcontext

        ctx = dict(companies=[dict(companyId="c", businessRegNo="1234567890")])
        first = MagicMock(
            side_effect=[
                ctx,
                dict(
                    hasNext=False, categoryLabels=[dict(categoryId=1, category1="매출")]
                ),
            ]
        )
        with patch.object(
            m, "session", side_effect=[nullcontext(first), m.Unavailable("private")]
        ) as sessions:
            report = m.diagnose(dict(company="c"), "1234567890")
            self.assertEqual(sessions.call_count, 2)
            self.assertEqual(report["verified"], 1)
            self.assertIn("2/2", report["phase"])
            self.assertNotIn("private", str(report))

    def test_company_mismatch_stops_labels(self):
        from .services import clobe_mcp as m
        from contextlib import nullcontext

        query = MagicMock(
            return_value=dict(
                companies=[dict(companyId="wrong", businessRegNo="1234567890")]
            )
        )
        with patch.object(m, "session", return_value=nullcontext(query)):
            result = m.diagnose({"company": "c"}, "1234567890")
            self.assertEqual(result["verified"], 0)
            query.assert_called_once_with("get_my_context", {})
