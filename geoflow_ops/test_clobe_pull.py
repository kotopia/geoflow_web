from collections import Counter
from datetime import date
from unittest.mock import Mock
from django.test import SimpleTestCase
from .services import clobe_pull as pull, clobe_mcp as mcp


class RemoteReadTests(SimpleTestCase):
    def test_real_envelope(self):
        for kind in (None, "SALES", "PURCHASE"):
            q = Mock(
                side_effect=[
                    dict(
                        content=[dict(id=1)],
                        hasNext=True,
                        nextCursor="c",
                        totalElements=2,
                        page=0,
                    ),
                    dict(content=[dict(id=2)], hasNext=False, page=1, totalElements=2),
                ]
            )
            self.assertEqual(
                [x["id"] for x in mcp.pages(q, "company", "a", "b", kind)], [1, 2]
            )
            last = q.call_args.args[1]
            if kind:
                self.assertEqual(last["page"], 1)
                self.assertEqual(last["type"], kind)
            else:
                self.assertEqual(last["cursor"], "c")

    def test_invalid_or_incomplete_is_not_empty(self):
        for page in [
            dict(),
            dict(content=None),
            dict(content=[], hasNext=True),
            dict(content=[{}], hasNext=True, nextCursor="same"),
            dict(content=[], hasNext=False, totalElements=1),
        ]:
            with self.assertRaises(mcp.Unavailable):
                list(mcp.pages(Mock(return_value=page), "c", "a", "b"))

    def test_scope(self):
        c = dict(companyId="example", businessRegNo="1234567890")
        for companies in ([], [c, c], [dict(c, companyId="other")]):
            q = Mock(return_value=dict(companies=companies))
            with self.assertRaises(mcp.Unavailable):
                pull.fetch(q, c["businessRegNo"], date.today(), date.today(), "example")
            q.assert_called_once_with("get_my_context", {})

    def test_repeated_labels_one_transaction(self):
        day = date(2026, 12, 1)
        r = dict(
            accountNumber="123-4567",
            transactionAt="2026-11-30T16:00:00Z",
            accountId=1,
            transactionId=4,
            inAmount=100,
            outAmount=0,
            afterBalance=300,
        )

        def prepare(rows, accounts):
            return pull.prepare(
                [("bank", x) for x in rows],
                "org",
                "1234567890",
                accounts,
                day,
                day,
                Counter(),
            )

        accounts = {"1234567": ["a"]}
        rows = prepare([r, dict(r, labelId=2)], accounts)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["moment"], "2026-12-01 01:00:00")
        self.assertFalse(prepare([r, dict(r, inAmount=1)], accounts))
        self.assertFalse(prepare([r], {}))
        self.assertFalse(prepare([r], {"1234567": ["a", "b"]}))

    def test_settled_amount_needs_remote_reference(self):
        invoice = dict(
            remote="inv",
            amount=100,
            kind="SALES",
            incoming=True,
            raw=dict(
                matchedCount=2,
                unmappedAmount=10,
                matchedTransactions=[
                    dict(bankTransactionId=3, matchedAmount=50),
                    dict(transactionId=4, amount=40),
                ],
            ),
        )
        banks = {
            str(i): [
                dict(
                    remote=str(i),
                    incoming=True,
                    amount=90,
                    raw=dict(accountId=1),
                    labels=[],
                )
            ]
            for i in (3, 4)
        }
        self.assertEqual([a for _, a in pull.pairs(invoice, banks)], [50, 40])
        for data in [
            dict(unmappedAmount=0),
            dict(matchedCount=1),
            dict(matchedTransactions=[]),
        ]:
            with self.assertRaises(ValueError):
                pull.pairs(dict(invoice, raw={**invoice["raw"], **data}), banks)
        banks["3"][0]["labels"] = [dict(linkedTaxInvoiceId="different")]
        with self.assertRaises(ValueError):
            pull.pairs(invoice, banks)

    def test_audit_grouping_and_partial_payment(self):
        from .services.clobe_audit import totals

        r = dict(accountId=1, transactionId=2, inAmount=70, outAmount=0)
        inv = dict(id="i", totalAmount=100, matchedCount=1, unmappedAmount=30)
        data, invalid = totals(
            [("bank", r), ("bank", dict(r, labelId=3)), ("SALES", inv)]
        )
        self.assertEqual(invalid, 0)
        self.assertEqual(data["in"], dict(count=1, amount=70))
        self.assertEqual(data["links"], dict(count=1, amount=70))
        self.assertEqual(totals([("bank", r), ("bank", dict(r, inAmount=80))])[1], 1)
        self.assertEqual(totals([("PURCHASE", dict(inv, unmappedAmount=None))])[1], 1)

    def test_split_labels_must_be_distinct_and_reconcile(self):
        inv = dict(
            raw=dict(
                matchedCount=1,
                unmappedAmount=0,
                matchedTransactions=[dict(transactionId=5)],
            ),
            kind="SALES",
            remote="i",
            amount=100,
            incoming=True,
        )
        labels = [
            dict(labelId=i, linkedTaxInvoiceId="i", labelAmount=v)
            for i, v in [(1, 60), (2, 40)]
        ]
        bank = dict(
            remote="1/5",
            raw=dict(accountId=1),
            labels=labels,
            incoming=True,
            amount=100,
        )
        self.assertEqual(pull.pairs(inv, {"5": [bank]})[0][1], 100)
        labels[1]["labelId"] = 1
        with self.assertRaises(pull.Review):
            pull.pairs(inv, {"5": [bank]})

    def test_history_only_requested_account_and_id(self):
        from .services.clobe_recovery import history

        src = [
            ("SALES", dict(matchedTransactions=[dict(transactionId=2, accountId=5)]))
        ]
        tx = dict(transactionId=2, accountId=5, transactionAt="2026-11-22")
        query = Mock(
            return_value=dict(
                content=[tx, dict(tx, accountId=6), dict(tx, transactionId=7)],
                hasNext=False,
            )
        )
        self.assertEqual(history(query, "c", src, date(2026, 12, 1)), [("bank", tx)])
        self.assertEqual(query.call_count, 1)
        self.assertEqual(
            history(query, "c", src + [("bank", tx)], date(2026, 12, 1)), []
        )
        self.assertEqual(query.call_count, 1)

    def test_signed_purchase_requires_consistent_allocations(self):
        invoice = dict(
            raw=dict(
                matchedCount=1,
                unmappedAmount=20,
                matchedTransactions=[dict(transactionId=2, matchedAmount=80)],
            ),
            kind="PURCHASE",
            remote="i",
            amount=100,
            incoming=False,
        )
        labels = [
            dict(labelId=i, linkedTaxInvoiceId="i", labelAmount=v)
            for i, v in [(1, -50), (2, -30)]
        ]
        bank = dict(
            remote="1/2",
            raw=dict(accountId=1),
            labels=labels,
            incoming=False,
            amount=80,
        )
        self.assertEqual(pull.pairs(invoice, {"2": [bank]})[0][1], 80)
        labels[1]["labelAmount"] = -20
        with self.assertRaises(pull.Review):
            pull.pairs(invoice, {"2": [bank]})
        with self.assertRaises(pull.Review):
            pull.pairs(dict(invoice, raw=dict(matchedCount=0, unmappedAmount=0)), {})

    def test_correction_preserves_signed_amount_and_no_fictitious_payment(self):
        from .services.clobe_audit import totals

        day = date(2026, 12, 1)
        r = dict(
            id="synthetic",
            type="SALES",
            isModified=True,
            reportingDate=str(day),
            issueDate=str(day),
            supplierRegNumber="1234567890",
            contractorRegNumber="1111111111",
            contractorCompanyName="test",
            totalAmount=-110,
            supplyValue=-100,
            taxAmount=-10,
            matchedCount=0,
            unmappedAmount=0,
        )
        rows = [("SALES", r)]
        (invoice,) = pull.prepare(rows, "org", "1234567890", {}, day, day, Counter())
        self.assertEqual(invoice["amount"], -110)
        self.assertEqual(pull.pairs(invoice, {}), [])
        data, invalid = totals(rows)
        self.assertEqual(
            (invalid, data["links"]["amount"], data["SALES"]["amount"]), (0, 0, -110)
        )
        self.assertFalse(
            pull.prepare(rows, "org", "1111111111", {}, day, day, Counter())
        )

    def test_review_does_not_store_raw_account_or_memo(self):
        report = Counter()
        raw = dict(
            transactionId=1,
            accountId=2,
            accountNumber="12345678901",
            transactionAt="2026-12-04",
            memo="private",
            outAmount=15,
        )
        pull.hold(report, "source", "test", kind="bank", raw=raw)
        self.assertEqual(report["pending"][0]["amount"], 15)
        self.assertNotIn("private", str(report))
        self.assertNotIn(raw["accountNumber"], str(report))
