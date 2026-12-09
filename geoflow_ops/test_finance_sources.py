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


class DirectLinkTests(SimpleTestCase):
    def setUp(self):
        self.org = uuid4()
        self.invoice = dict(id=uuid4(), my_org_unit_id=self.org, direction="sales", amount=100,
                            contract_id=uuid4(), partner_id=uuid4(), status="issued", updated_at=date(2026, 9, 21))
        self.bank = dict(id=uuid4(), my_org_unit_id=self.org, direction="in", amount=100,
                         partner_id=None, contract_id=None, office_common=False, split=False,
                         updated_at=date(2026, 9, 22))
        self.cur = MagicMock()
        self.cur.fetchone.return_value = (0, 0)

    def save(self, kind="invoice", **changes):
        source, other = (self.invoice, self.bank) if kind == "invoice" else (self.bank, self.invoice)
        post = dict(candidate="direct:" + str(other["id"]), amount="100",
                    version=source["updated_at"].isoformat(), other_version=other["updated_at"].isoformat())
        post.update(changes)
        with (patch("geoflow_ops.views_finance._default_project_id", return_value=None),
              patch.object(settlement, "_semantic_code", side_effect=lambda alias, key, default: default),
              patch.object(settlement, "source_record", side_effect=[self.invoice, self.bank]) as read):
            settlement.save_direct(self.cur, "tenant", kind, source["id"], post)
            self.assertEqual([c.args[1:] for c in read.call_args_list], [
                ("invoice", self.invoice["id"], True), ("transaction", self.bank["id"], True)])

    def test_same_amount_nearby_with_unmatched_bank_name(self):
        row = dict(amount_match=True, partner_match=False, contract_match=False, days=1)
        self.assertTrue(settlement.direct_recommendation(row))
        self.assertFalse(settlement.direct_recommendation(dict(row, days=61)))
        self.assertFalse(settlement.direct_recommendation(dict(row, amount_match=False)))

    def test_both_directions_write_same_pair_without_claim(self):
        for kind in ("invoice", "transaction"):
            self.cur.reset_mock()
            self.save(kind)
            inserts = [c.args for c in self.cur.execute.call_args_list if "INSERT INTO" in c.args[0]]
            self.assertEqual(len(inserts), 1)
            self.assertIn("fin.invoice_bank_links", inserts[0][0])
            self.assertEqual(inserts[0][1], [self.invoice["id"], self.bank["id"], 100])

    def test_reject_stale_cross_company_cancelled_wrong_direction_and_excess(self):
        with self.assertRaises(ValueError):
            self.save(other_version="stale")
        for field, value in [("my_org_unit_id", uuid4()), ("direction", "out")]:
            with patch.dict(self.bank, {field: value}), self.assertRaises(ValueError):
                self.save()
        with patch.dict(self.invoice, status="cancelled"), self.assertRaises(ValueError):
            self.save()
        for used in [(1, 0), (0, 1)]:
            self.cur.fetchone.return_value = used
            with self.assertRaises(ValueError):
                self.save()
        self.assertFalse(any("INSERT INTO" in c.args[0] for c in self.cur.execute.call_args_list))

    def test_auto_fill_per_field_in_both_directions(self):
        self.bank["partner_id"] = uuid4()
        self.invoice["partner_id"] = None
        self.save("transaction", amount="50")
        updates = [c.args for c in self.cur.execute.call_args_list if "UPDATE fin." in c.args[0] and "updated_at" not in c.args[0]]
        self.assertIn("UPDATE fin.transactions SET contract_id", updates[0][0])
        self.assertEqual(updates[0][1], [self.invoice["contract_id"], None, self.bank["id"]])
        self.assertIn("UPDATE fin.tax_invoices SET partner_id", updates[1][0])
        self.assertEqual(updates[1][1], [self.bank["partner_id"], self.invoice["id"]])

    def test_existing_values_require_explicit_decision(self):
        self.bank.update(contract_id=uuid4(), partner_id=uuid4())
        with self.assertRaises(ValueError):
            self.save()
        self.save(resolve_contract="keep", resolve_partner="bank")
        updates = [c.args for c in self.cur.execute.call_args_list if "UPDATE fin." in c.args[0] and "updated_at" not in c.args[0]]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][1], [self.bank["partner_id"], self.invoice["id"]])

    def test_office_and_split_protection(self):
        self.bank["office_common"] = True
        self.assertEqual([f["field"] for f in settlement.sync_fields(self.invoice, self.bank)], ["partner"])
        self.bank["split"] = True
        self.assertEqual(settlement.sync_fields(self.invoice, self.bank), [])

    def test_unlink_is_pair_scoped(self):
        self.save("transaction", unlink="1")
        sql, args = self.cur.execute.call_args_list[0].args
        self.assertIn("DELETE FROM fin.invoice_bank_links", sql)
        self.assertEqual(args, [self.invoice["id"], self.bank["id"]])


class SourceOrgTests(SimpleTestCase):
    def test_contract_or_account_must_match_explicit_company(self):
        from . import finance_security_views as views

        org = str(uuid4())
        for field in ("contract_id", "account_id"):
            request = MagicMock(POST={field: str(uuid4()), "my_org_unit_id": org})
            with patch.object(views, "_linked_org_id", side_effect=lambda a, t, pk, c: org if pk else None):
                self.assertIsNone(views._validate_contract_account_org("tenant", request))
                request.POST["my_org_unit_id"] = str(uuid4())
                self.assertEqual(views._validate_contract_account_org("tenant", request).status_code, 400)


class InvoicePresentationTests(SimpleTestCase):
    def test_invoice_heading_note_and_confirmed_status(self):
        source = dict(source_item_name="측량조사 용역", contract_code="C26001", source_note="원본 비고",
                      partner="수도사업소", memo="사용자 기록", amount=110, supply_amount=100, vat_amount=10)
        context = dict(kind="invoice", target="claim", source=source, summary={"bank_candidates": 1})
        template = "geoflow_ops/finance/_source_popup.html"
        html = render_to_string(template, context)
        self.assertLess(html.index("측량조사 용역"), html.index("수도사업소"))
        for expected in ("100원 / 10원", "C26001", "원본 비고", "사용자 기록", "data-open-links"):
            self.assertIn(expected, html)
        context.update(summary={"settled": True}, direct_amount=110, direct_rest=0)
        html = render_to_string(template, context)
        self.assertIn("정산이 완료되었습니다", html)
        self.assertNotIn("data-open-links", html)

    def test_hometax_source_columns(self):
        from .finance_import_views_v3 import _headers

        mapping = _headers(["작성일자", "품목명", "비고", "거래처"])
        self.assertEqual(mapping["source_item_name"], 1)
        self.assertEqual(mapping["source_note"], 2)
