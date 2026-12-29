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
