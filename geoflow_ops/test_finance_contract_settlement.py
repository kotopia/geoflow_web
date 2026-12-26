from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from . import finance_contract_settlement as cs
from .test_finance_permissions import request_for


def source(kind, amount, direct=0, uid=None, target="assigned", original=None):
    return dict(
        id=uid or str(uuid4()),
        kind=kind,
        amount=amount,
        original=original or amount,
        direct=direct,
        target=target,
        allocated=amount if target else 0,
        title="용역",
        partner_id=None,
        day=None,
    )


def bill(amount, *payments):
    return dict(
        id=str(uuid4()),
        kind="claim",
        amount=amount,
        invoices=[source("invoice", amount)],
        banks=list(payments),
    )


class ContractSettlementTests(SimpleTestCase):
    def test_split_and_direct_are_not_double_counted(self):
        r = cs.summarize(
            [
                bill(99, source("transaction", 99, 99)),
                bill(132, source("transaction", 66, 66), source("transaction", 44, 44)),
                dict(bill(99), invoices=[]),
            ],
            330,
            True,
        )
        self.assertEqual(
            (r["unpaid"], r["remaining"], r["banks"], r["received"], r["invoices"]),
            (121, 121, 3, 209, 2),
        )
        self.assertEqual(r["lines"][2]["status"], "미발행")

    def test_multiyear_unbilled_not_due(self):
        r = cs.summarize(
            [bill(110, source("transaction", n)) for n in [110, 110, 80]], 440, True
        )
        self.assertEqual((r["unbilled"], r["unpaid"], r["remaining"]), (110, 30, 140))

    def test_one_bank_entry_across_two_claims(self):
        uid = str(uuid4())
        r = cs.summarize(
            [bill(n, source("transaction", n, uid=uid, original=80)) for n in [30, 50]],
            80,
            True,
        )
        self.assertEqual((r["banks"], r["received"]), (1, 80))

    def test_direct_only_is_not_a_claim(self):
        r = cs.summarize(
            [source(kind, 50, 50, target=None) for kind in cs.SOURCES], 100, True
        )
        self.assertEqual(
            (r["bills"], r["received"], r["remaining"], r["unpaid"]), (0, 50, 50, 0)
        )

    def test_outsource_and_duplicate_review(self):
        r = cs.summarize(
            [
                dict(
                    bill(44, source("transaction", 11), source("transaction", 11)),
                    kind="payment",
                )
            ],
            88,
            False,
        )
        self.assertEqual((r["unpaid"], r["remaining"]), (22, 66))
        self.assertTrue(any("중복" in x["reason"] for x in r["review"]))

    @patch(
        "geoflow_ops.services.entity_access.current_db_alias",
        return_value="tenant-test",
    )
    def test_finance_and_contract_both_required(self, alias):
        for req in (
            request_for({"contracts.view"}),
            request_for({"finance.view"}, method="post"),
        ):
            with self.assertRaises(PermissionDenied):
                cs.contract_settlement(req, uuid4())
        with patch.object(
            cs, "authorize_scope_read", return_value=False
        ), self.assertRaises(PermissionDenied):
            cs.contract_settlement(request_for({"finance.view"}), uuid4())
