from datetime import date
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from . import finance_overview as report
from .test_finance_permissions import request_for


class OverviewTests(SimpleTestCase):
    def test_contract_only_cannot_read_finance(self):
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            for view, args in [
                (report.overview, ()),
                (report.contract_finance, (uuid4(),)),
            ]:
                with self.assertRaises(PermissionDenied):
                    view(request_for({"contracts.view"}), *args)

    def test_tenant_and_contract_boundaries(self):
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias", return_value="other"
        ):
            with self.assertRaises(PermissionDenied):
                report.overview(request_for({"finance.view"}))
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            with self.assertRaises(PermissionDenied):
                report.contract_finance(request_for({"finance.view"}), uuid4())
            with self.assertRaises(PermissionDenied):
                report.contract_finance(
                    request_for({"finance.view", "contracts.view"}, method="post"),
                    uuid4(),
                )

    def test_months_roll_over_and_use_tenant_codes(self):
        db = MagicMock()
        cur = db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [
            (date(2026, 1, 1), "credit", 100),
            (date(2026, 1, 1), "debit", 30),
        ]
        with patch.object(report, "connections", {"tenant": db}), patch.object(
            report, "directions", return_value=("credit", "debit")
        ):
            months = report.movements("tenant", "company", date(2026, 1, 6), 6)
        self.assertEqual(months[0]["month"], date(2025, 8, 1))
        self.assertEqual(months[-1]["net"], 70)
        self.assertEqual(cur.execute.call_args.args[1][-1], "company")

    def test_unsettled_and_unbilled_are_different(self):
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchall.return_value = [
            ("c", "A", "B", 500, "1")
        ]
        rows = [
            dict(cid="c", kind="claim", total=300, settled=120, balance=180),
            dict(cid="c", kind="payment", total=100, settled=80, balance=20),
            dict(cid="other", kind="claim", total=10, settled=10, balance=0),
        ]
        with patch.object(report, "connections", {"tenant": db}):
            c = report.contracts_for("tenant", "", "c", rows)["c"]
        self.assertEqual(
            (c["remaining"], c["unbilled"], c["payable"], c["rate"]), (180, 200, 20, 40)
        )

    def test_invalid_budget_rejected_before_writing(self):
        for value in ("-1", "1.25", "", "0", "9" * 19):
            data = {"revision": "0", "supply": "500", "cost_a": value}
            self.assertEqual(
                report.save_budget("tenant", "c", data, [{"id": "a"}]).status_code, 400
            )
