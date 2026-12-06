from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.http import QueryDict
from django.test import SimpleTestCase

from .finance_ledger_tools import apply_rules, parse_parts, rule_save, split_transaction
from .test_finance_permissions import request_for


class LedgerToolsTests(SimpleTestCase):
    def test_allocations_require_exact_total_and_valid_company_contracts(self):
        post = QueryDict("amount=200&amount=30&target=site&target=office&category=loan&category=fee")
        categories = {"loan": 1, "fee": 2}
        parts = parse_parts(post, categories, {"site"}, 230)
        self.assertEqual(parts, [(200, 1, "site", False), (30, 2, None, True)])
        with self.assertRaises(ValueError):
            parse_parts(post, categories, {"site"}, 231)
        with self.assertRaises(ValueError):
            parse_parts(post, categories, {"other"}, 230)

    @patch("geoflow_ops.finance_ledger_tools.rules_for")
    def test_rule_requires_same_company_direction_and_text(self, rules):
        rules.return_value = [dict(org="one", direction="out", pattern="aws", enabled=True, usable=True,
                                   code="cloud", office=True, contract_id=None, partner_id=None)]
        def row(org="one", direction="out", description="AWS", category=""):
            return dict(selectable=True, payload=dict(my_org_unit_id=org, transaction_type=direction,
                                                      description=description, category_code=category))
        batch = [row(), row(org="two"), row(direction="in"), row(description="AWS 2"), row(category="other")]
        apply_rules("tenant", batch)
        self.assertEqual([r["payload"]["category_code"] for r in batch], ["cloud", "", "", "", "other"])
        self.assertEqual(batch[0]["payload"]["contract_id"], "office")
        self.assertNotIn("contract_id", batch[-1]["payload"])

    @patch("geoflow_ops.services.entity_access.current_db_alias", return_value="tenant-test")
    def test_reader_cannot_split_or_change_rules(self, _alias):
        with self.assertRaises(PermissionDenied):
            rule_save(request_for({"finance.view"}, method="post"))
        with self.assertRaises(PermissionDenied):
            split_transaction(request_for({"finance.view"}, method="post"), uuid4())
