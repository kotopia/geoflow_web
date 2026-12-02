import os
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from django.template.loader import get_template
from django.test import SimpleTestCase
from django.urls import resolve, reverse

from .services.ibk_config import seal, unseal


class IBKCollectionTests(SimpleTestCase):
    def test_route_and_forms(self):
        self.assertEqual(resolve(reverse("tenant:finance_ibk")).url_name, "finance_ibk")
        template = get_template("geoflow_ops/finance/ibk_collection.html").template
        from django.template import Context
        # Render the page content independently of the tenant navigation.
        block = next(n for n in template.nodelist[0].nodelist if getattr(n, "name", "") == "content")
        ctx = {"state": ("account", "주거래", date.today(), True, "완료", None, 0, 0)}
        html = block.render(Context({**ctx, "admin": True, "edit": True}))
        self.assertIn("설정 저장", html)
        self.assertIn("지금 가져오기", html)
        self.assertIn('type="password"', html)
        readonly = block.render(Context(ctx))
        self.assertNotIn("설정 저장", readonly)
        self.assertNotIn("지금 가져오기", readonly)

    def test_credentials_bound_to_company_account_and_tenant(self):
        group, account, org = [uuid4() for _ in range(3)]
        values = ["0000000000", "0000", "0000000"]
        with patch.dict(os.environ, GEOFLOW_IBK_KEY=Fernet.generate_key().decode()):
            token = seal(group, account, org, values)
            self.assertEqual(unseal(group, account, org, token), values)
            for scope in [(uuid4(), account, org), (group, uuid4(), org), (group, account, uuid4())]:
                with self.assertRaises(ValueError):
                    unseal(*scope, token)
