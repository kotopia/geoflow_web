import os
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import Client, RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve

from geoflow_ops import contract_sheet_api as api


URL = "/api/temp/contracts/"
KEY = "unit-test-contract-export-key"
CONFIG = {
    "TEMP_CONTRACT_LIST_API_ENABLED": "1",
    "TEMP_CONTRACT_LIST_API_KEY": KEY,
    "TEMP_CONTRACT_LIST_GROUP_CODE": "fixture-group",
}


def fixture_config(alias="fixture_tenant"):
    return SimpleNamespace(
        db_alias=alias, db_name="fixture_db", db_host="example.invalid",
        db_port=5432, db_user="fixture_user", db_password="test-secret-ref",
    )


def fixture_connection_config(config):
    return {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": config.db_name, "HOST": config.db_host, "PORT": config.db_port,
        "USER": config.db_user,
    }


def fixtures():
    contract = SimpleNamespace(
        id="c1", legacy_id=12, code="C-001", name="계약",
        start_date="2026-01-01", end_date="2026-12-31",
        amount=Decimal("33000000"), status="진행", kind="용역", division="GIS",
        client_id="p1", client=SimpleNamespace(name="발주처"),
        sub_client_id="p2", sub_client=SimpleNamespace(name="하도급처"),
        org_unit_id="o1", org_unit=SimpleNamespace(name="본사"),
        description="비고", ext={"region": "충남"}, created_at=None, updated_at=None,
    )
    projects = [
        SimpleNamespace(
            id="p" + str(i), contract_id="c1", code="PR-" + str(i),
            name="프로젝트", start_date=None, end_date=None, status="진행",
            description="", org_unit_id="o1", ext={}, created_at=None, updated_at=None,
        )
        for i in (1, 2)
    ]
    return contract, projects


class ContractSheetApiTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @patch.dict(os.environ, {"TEMP_CONTRACT_LIST_API_ENABLED": "0"})
    @patch.object(api, "_ensure_configured_tenant_connection")
    def test_disabled_default_is_404_without_database(self, tenant):
        self.assertEqual(api.contract_list(self.factory.get(URL)).status_code, 404)
        tenant.assert_not_called()

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "_ensure_configured_tenant_connection")
    def test_invalid_or_missing_header_cannot_read(self, tenant):
        for key in ("", "incorrect", "비밀"):
            response = api.contract_list(
                self.factory.get(URL + "?key=" + KEY, HTTP_X_GEOFLOW_TEMP_KEY=key)
            )
            self.assertEqual(response.status_code, 403)
        tenant.assert_not_called()

    @patch.dict(os.environ, {**CONFIG, "TEMP_CONTRACT_LIST_API_KEY": ""})
    @patch.object(api, "_ensure_configured_tenant_connection")
    def test_empty_configured_key_never_authorizes(self, tenant):
        self.assertEqual(
            api.contract_list(self.factory.get(URL, HTTP_X_GEOFLOW_TEMP_KEY=KEY)).status_code,
            403,
        )
        tenant.assert_not_called()

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "_ensure_configured_tenant_connection")
    def test_write_methods_not_allowed(self, tenant):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertEqual(
                api.contract_list(self.factory.generic(method, URL, HTTP_X_GEOFLOW_TEMP_KEY=KEY)).status_code,
                405,
            )
        tenant.assert_not_called()

    @override_settings(SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies")
    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "_read_contract_rows")
    @patch.object(api, "_ensure_configured_tenant_connection", return_value="fixture_tenant")
    def test_existing_url_and_header_through_middleware(self, tenant, read):
        contract, projects = fixtures()
        read.return_value = [api._contract_payload(contract, projects)]
        self.assertEqual(resolve(URL).view_name, "tenant:temp_contract_list")
        client = Client(HTTP_HOST="geoflow.co.kr")
        for query in ("", "?tenant_db_alias=default&group_code=other"):
            response = client.get(URL + query, secure=True, HTTP_X_GEOFLOW_TEMP_KEY=KEY)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response["Cache-Control"])
            data = response.json()
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["contract_code"], "C-001")
            self.assertEqual(data[0]["amount"], "33000000")
            self.assertEqual(data[0]["org_unit_name"], "본사")
        self.assertEqual(tenant.call_count, 2)
        read.assert_called_with("fixture_tenant")

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "_read_contract_rows")
    @patch.object(api, "_ensure_configured_tenant_connection", side_effect=RuntimeError("sensitive details"))
    def test_failure_is_generic_and_does_not_fallback(self, tenant, read):
        response = api.contract_list(self.factory.get(URL, HTTP_X_GEOFLOW_TEMP_KEY=KEY))
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive", response.content.decode())
        read.assert_not_called()

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "GroupDBConfig")
    @patch.object(api, "connections")
    @override_settings(CENTRAL_DB_ALIAS="default")
    def test_active_configured_group_only(self, connections, configs):
        config = fixture_config()
        connections.settings = {"default": {}, config.db_alias: fixture_connection_config(config)}
        lookup = configs.objects.using.return_value.select_related.return_value.get
        lookup.return_value = config
        self.assertEqual(api._ensure_configured_tenant_connection(), config.db_alias)
        configs.objects.using.assert_called_once_with("default")
        lookup.assert_called_once_with(group__code="fixture-group", group__status="active")

    @patch.dict(os.environ, {**CONFIG, "TEMP_CONTRACT_LIST_GROUP_CODE": ""})
    @patch.object(api, "GroupDBConfig")
    def test_unconfigured_group_fails_before_database(self, configs):
        with self.assertRaises(RuntimeError):
            api._ensure_configured_tenant_connection()
        configs.objects.using.assert_not_called()

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "GroupDBConfig")
    @patch.object(api, "connections")
    @override_settings(CENTRAL_DB_ALIAS="default")
    def test_rejects_central_alias_and_mismatching_registration(self, connections, configs):
        lookup = configs.objects.using.return_value.select_related.return_value.get
        lookup.return_value = fixture_config("default")
        with self.assertRaises(RuntimeError):
            api._ensure_configured_tenant_connection()
        config = fixture_config()
        lookup.return_value = config
        connections.settings = {
            "default": {},
            config.db_alias: {**fixture_connection_config(config), "NAME": "other_db"},
        }
        with self.assertRaises(RuntimeError):
            api._ensure_configured_tenant_connection()
        connections.__getitem__.assert_not_called()

    @patch.dict(os.environ, CONFIG)
    @patch.object(api, "GroupDBConfig")
    @patch.object(api, "connections")
    @patch.object(api, "resolve_tenant_db_password", return_value="test-password")
    @override_settings(CENTRAL_DB_ALIAS="default")
    def test_cold_connection_uses_current_secret_resolver(self, secret, connections, configs):
        config = fixture_config()
        registry = {"default": {"OPTIONS": {}}}
        connections.settings = registry
        configs.objects.using.return_value.select_related.return_value.get.return_value = config
        # Keep settings registry isolated from unrelated tests.
        with patch.object(api, "settings", SimpleNamespace(CENTRAL_DB_ALIAS="default", DATABASES=registry)):
            self.assertEqual(api._ensure_configured_tenant_connection(), config.db_alias)
        secret.assert_called_once_with("test-secret-ref")
        self.assertEqual(registry[config.db_alias]["NAME"], "fixture_db")
        self.assertEqual(registry[config.db_alias]["PASSWORD"], "test-password")

    @patch.object(api, "Contract")
    @patch.object(api, "Project")
    @patch.object(api, "connections")
    @patch.object(api, "transaction")
    def test_read_only_transaction_and_legacy_json_fields(self, tx, connections, Project, Contract):
        contract, projects = fixtures()
        Contract.objects.using.return_value.select_related.return_value.order_by.return_value = [contract]
        Project.objects.using.return_value.filter.return_value.order_by.return_value = projects
        rows = api._read_contract_rows("fixture_tenant")
        tx.atomic.assert_called_once_with(using="fixture_tenant")
        connections.__getitem__.assert_called_once_with("fixture_tenant")
        cursor = connections.__getitem__.return_value.cursor.return_value.__enter__.return_value
        cursor.execute.assert_called_once_with("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        Contract.objects.using.assert_called_once_with("fixture_tenant")
        Project.objects.using.assert_called_once_with("fixture_tenant")
        Project.objects.using.return_value.filter.assert_called_once_with(contract_id__in=["c1"])
        expected_keys = {
            "contract_id", "legacy_id", "contract_code", "contract_name", "project_id",
            "project_code", "project_name", "project_codes", "start_date", "end_date",
            "amount", "status", "kind", "division", "client_id", "client_name",
            "sub_client_id", "sub_client_name", "org_unit_id", "org_unit_name",
            "description", "ext", "created_at", "updated_at", "projects",
        }
        self.assertEqual(set(rows[0]), expected_keys)
        self.assertEqual(rows[0]["project_codes"], ["PR-1", "PR-2"])
        self.assertEqual(rows[0]["projects"][1]["code"], "PR-2")
        self.assertEqual(rows[0]["client_name"], "발주처")
        self.assertEqual(rows[0]["sub_client_name"], "하도급처")
        self.assertEqual(rows[0]["org_unit_name"], "본사")

    def test_no_project_keeps_flat_fields(self):
        contract, _ = fixtures()
        row = api._contract_payload(contract, [])
        self.assertIsNone(row["project_id"])
        self.assertEqual(row["project_codes"], [])
        self.assertEqual(row["projects"], [])
