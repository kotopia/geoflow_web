from datetime import date
from uuid import uuid4
from unittest.mock import MagicMock, patch

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from . import finance_ledger_tools as tools
from . import finance_settlement as settlement
from .services.finance_lists import filter_sources, period_filter


class SourceListTests(SimpleTestCase):
    def test_invoice_written_date_and_search(self):
        rows = [dict(written_date=day, issued_date=date(2026, 2, 2), type="s", partner="한빛",
                     total=100, allocated=50) for day in (date(2025, 12, 31), date(2026, 1, 1))]
        query = dict(year="2026", month="1", direction="in", link="partial", q="한빛")
        period = period_filter(query, rows, "written_date")
        self.assertIn(2025, period["years"])
        found = filter_sources(query, rows, period, invoice=True, directions={"in": "s", "out": "p"})
        self.assertEqual(found, rows[1:])
        self.assertTrue(found[0]["incoming"])

    def test_annual_split_uses_whole_bank_amount(self):
        rows = [dict(date=date(2024, 2, 29), type="withdraw", amount=40, original_amount=100,
                     allocated=100, memo="현장")]
        query = dict(year="2024", month="13", link="full", direction="out", q="현장")
        period = period_filter(query, rows, "date")
        self.assertIsNone(period["month"])
        self.assertEqual(filter_sources(query, rows, period, invoice=False,
                                        directions={"in": "deposit", "out": "withdraw"}), rows)
        self.assertFalse(rows[0]["incoming"])

    def test_direct_invoice_link_uses_its_own_year(self):
        period = period_filter({"id": "invoice"}, [{"written_date": date(2021, 12, 1)}], "written_date")
        self.assertEqual(period["year"], 2021)

    def test_ranking_ignores_cancelled_and_fully_allocated(self):
        rows = [dict(is_deleted=False, assigned=0, status=status, available=available,
                     contract_match=True, partner_match=True, amount_match=False, date_match=False)
                for status, available in [("cancelled", 40), ("ok", 0), ("ok", 40)]]
        with patch.object(settlement, "_semantic_code", return_value="cancelled"):
            settlement.rank_targets("tenant", "claim", rows)
        self.assertEqual([r["recommended"] for r in rows], [True, False, False])


class PreviewTests(SimpleTestCase):
    def row(self, **changes):
        payload = dict(my_org_unit_id="company", transaction_date="2026-12-01", transaction_type="in",
                       source_partner_name="(주)한빛", amount="100")
        payload.update(changes)
        return dict(payload=payload, selectable=True)

    def suggest(self, rows, count=1):
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchall.return_value = [
            (i, "company", "sales", 100, date(2026, 11, 15), "partner", "한빛", "contract")
            for i in range(count)]
        with (patch.object(tools, "connections", {"tenant": db}),
              patch.object(tools, "category_rules", return_value=[dict(code="contract_payment", active=True)]),
              patch("geoflow_ops.views_finance._semantic_code", side_effect=lambda a, k, v: v)):
            tools.suggest_invoices("tenant", rows)

    def test_unique_invoice_preserves_user_category(self):
        row = self.row(category_code="manual")
        self.suggest([row])
        self.assertEqual(row["payload"]["contract_id"], "contract")
        self.assertEqual(row["payload"]["category_code"], "manual")
        self.assertNotIn("claim_id", row["payload"])

    def test_ambiguous_invoice_or_repeated_bank_row(self):
        for count, rows in [(2, [self.row()]), (1, [self.row(), self.row()])]:
            self.suggest(rows, count)
            for row in rows:
                self.assertNotIn("contract_id", row["payload"])
                self.assertIn("확인 필요", row["rule_notice"])

    def test_mismatch_rule_and_duplicate_are_skipped(self):
        rows = [self.row(my_org_unit_id="other"), self.row(partner_id="other"), self.row(amount="90"),
                self.row(transaction_type="out"), self.row(transaction_date="2026-10-01"),
                self.row(transaction_date="2027-02-01"), dict(self.row(), duplicate=True),
                dict(self.row(), rule_notice="반복 규칙 적용")]
        self.suggest(rows)
        self.assertFalse(any("contract_id" in r["payload"] for r in rows))


class PopupTests(SimpleTestCase):
    def setUp(self):
        self.first, self.second = uuid4(), uuid4()
        self.options = [
            dict(id=self.first, title="기성금", assigned=40, eligible=True, recommended=True, total=100, related_amount=65),
            dict(id=self.second, title="준공금", assigned=0, eligible=True, recommended=True, total=80, related_amount=70),
        ]

    def test_summary_counts_only_linked_targets(self):
        self.assertEqual(settlement.popup_summary({"amount": 90}, self.options),
                         dict(target_total=100, remaining=50, related_total=65, candidate_count=1))

    def test_save_and_unlink_preserve_other_targets(self):
        post = dict(candidate=str(self.second), amount="30")
        self.assertEqual(settlement.popup_allocations(post, self.options), {self.first: 40, self.second: 30})
        self.options[1]["assigned"] = 30
        self.assertEqual(settlement.popup_allocations(dict(post, unlink="1"), self.options), {self.first: 40})

    def test_reject_unknown_inactive_or_invalid_amount(self):
        for value in ("", "0", "-1", "1.5", "1" * 19):
            with self.assertRaises(ValueError):
                settlement.popup_allocations(dict(candidate=str(self.first), amount=value), self.options)
        self.options[1]["eligible"] = False
        for pk in (uuid4(), self.second):
            with self.assertRaises(ValueError):
                settlement.popup_allocations(dict(candidate=str(pk), amount="20"), self.options)

    def test_linked_invoice_shows_settlement_in_same_style_without_write_access(self):
        source = dict(amount=90, partner="테스트", contract="측량", supply_amount=82, vat_amount=8)
        html = render_to_string("geoflow_ops/finance/_source_popup.html", dict(
            source=source, summary=settlement.popup_summary(source, self.options),
            assigned=40, kind="invoice", target="claim", options=self.options, can_write=False,
        ))
        self.assertIn('<b class="current">세금계산서<small>90원', html)
        self.assertIn('<b class="current">입금<small>65원', html)
        self.assertEqual(html.count('type="radio"'), 2)
        self.assertNotIn('name="amount"', html)
        self.assertNotIn('name="unlink"', html)
