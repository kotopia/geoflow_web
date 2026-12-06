from datetime import date
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from . import finance_pages_v4 as views


class LedgerImportResultTests(SimpleTestCase):
    def test_batch_is_visible_and_keeps_full_year_summary(self):
        request = RequestFactory().get("/finance/ledger/", {"year": "2025", "batch": "new"})
        request.session = {views.SESSION_KEY: "company"}
        rows = [
            dict(date=date(2025, 1, 2), type="out", category="labor", amount=100,
                 contract_id="", office_common=False, org_unit_id="company", batch=batch)
            for batch in ("old", "new")
        ]
        with (
            patch.object(views, "require_tenant_context", return_value="test"),
            patch.object(views.v2, "_master_data", return_value=([{"id": "company"}], [], [], [], [])),
            patch.object(views.v2, "_rows", return_value=([], [], [], rows)),
            patch.object(views.v2, "_refs", return_value={}),
            patch.object(views.v2.legacy, "_semantic_code", side_effect=lambda alias, key, default: default),
            patch.object(views, "can_edit_finance", return_value=False),
            patch("geoflow_ops.services.ledger_reporting.category_rules",
                  return_value=[{"code": "labor", "treatment": "expense"}]),
            patch.object(views, "render", side_effect=lambda request, template, context: context),
        ):
            context = views.finance_section(request, "ledger")
            self.assertEqual(context["transactions"], [rows[1]])
            self.assertEqual(context["ledger"]["totals"]["expense"], 200)
            request = RequestFactory().get("/finance/ledger/", {"year": "2025"})
            request.session = {}
            context = views.finance_section(request, "ledger")
            self.assertEqual(context["transactions"], rows)
            self.assertEqual(context["ledger"]["year"], 2025)


class LedgerMemoTests(SimpleTestCase):
    def test_memo_edit_checks_version_and_finance_access(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from . import finance_security_views as security

        version = datetime(2026, 1, 1, tzinfo=timezone.utc)
        request = RequestFactory().post("/", {"version": version.isoformat(), "memo": "현장\n장비"})
        request.user = SimpleNamespace(is_authenticated=True)
        db = MagicMock()
        cursor = db.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(version,), None]
        with (
            patch.object(security, "_require_write", return_value="tenant") as access,
            patch.object(security, "connections", {"tenant": db}),
        ):
            self.assertEqual(security.transaction_memo(request, "record").status_code, 200)
            access.assert_called_once_with(request)
            self.assertEqual(cursor.execute.call_args.args[1], ["현장\n장비", "record", version])
            self.assertEqual(security.transaction_memo(request, "record").status_code, 409)
            request.POST = {"memo": ""}
            self.assertEqual(security.transaction_memo(request, "record").status_code, 400)
            self.assertEqual(cursor.execute.call_count, 2)
