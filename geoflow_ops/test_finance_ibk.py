import os
from datetime import date
from unittest.mock import Mock, patch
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

    def test_public_form_check_never_fills_credentials_or_submits(self):
        from .services.ibk_collector import prepare_inquiry, URL
        page = Mock(url=URL)
        prepare_inquiry(page)
        controls = page.locator.return_value.locator.return_value
        controls.fill.assert_not_called()
        controls.get_by_text.return_value.click.assert_called_with(trial=True)

    def test_install_dialog_stops_inquiry_before_credentials(self):
        from .services.ibk_collector import InquiryFailure, prepare_inquiry, URL
        page = Mock(url=URL)
        dialog = Mock(message="Agent가 설치되어 있지 않습니다. 설치페이지로 이동하시겠습니까?")
        page.goto.side_effect = lambda *a, **kw: page.on.call_args.args[1](dialog)
        with self.assertRaisesMessage(InquiryFailure, "IBK 조회 환경 · 은행 프로그램 설치 안내"):
            prepare_inquiry(page, ("account", "pin", "business"))
        page.locator.assert_not_called()
        dialog.dismiss.assert_called_once()

    def test_container_requires_agent_before_form_access(self):
        from .services.ibk_collector import InquiryFailure, prepare_inquiry, URL
        page = Mock(url=URL)
        page.wait_for_function.side_effect = TimeoutError
        with self.assertRaisesMessage(InquiryFailure, "IBK 보안 프로그램 연결 확인 실패"):
            prepare_inquiry(page, ("account", "pin", "business"), agent=True)
        page.locator.assert_not_called()

    def test_nos_must_respond_before_credentials(self):
        from .services.ibk_collector import InquiryFailure, prepare_inquiry, URL
        page = Mock(url=URL)
        page.wait_for_event.side_effect = TimeoutError
        with self.assertRaisesMessage(InquiryFailure, "nProtect 연결 확인 실패"):
            prepare_inquiry(page, ("account", "pin", "business"), agent=True)
        page.goto.assert_called_once()
        page.locator.assert_not_called()

    def test_local_agent_route_is_scoped_to_inquiry_and_container(self):
        from .services.ibk_collector import inquiry_form, URL
        for enabled, origin, address, allowed in (
            (True, URL, "https://127.0.0.1:21300/?t=test", True),
            (False, URL, "https://127.0.0.1:21300/?t=test", False),
            (True, URL, "https://127.0.0.1:14440/", True),
            (False, URL, "https://127.0.0.1:14440/", False),
            (True, URL, "https://127.0.0.1:8000/", False),
            (True, "https://www.ibk.co.kr/", "https://127.0.0.1:21300/", False),
        ):
            with self.subTest(enabled=enabled, origin=origin, address=address):
                page = Mock(url=URL)
                route = Mock()
                route.request.url = address
                route.request.frame.url = origin
                route.request.method = "GET"
                def ready_response(*args, **kwargs):
                    response = Mock(url="https://127.0.0.1:14441/", ok=True)
                    response.request.method = "POST"
                    self.assertTrue(kwargs["predicate"](response))
                    return response
                page.wait_for_event.side_effect = ready_response
                with inquiry_form(page, agent=enabled):
                    page.context.route.call_args.args[1](route)
                self.assertEqual(route.continue_.called, allowed)
                self.assertEqual(route.abort.called, not allowed)

    def test_reload_public_form_once_for_interrupted_bank_script(self):
        from .services.ibk_collector import prepare_inquiry, URL
        page = Mock(url=URL)
        failed = Mock(url="https://kiup.ibk.co.kr/uib/js/common.js",
                      resource_type="script", failure="net::ERR_NETWORK_CHANGED")
        def interrupt_script(*args, **kwargs):
            callbacks = dict(call.args for call in page.on.call_args_list)
            callbacks["requestfailed"](failed)
            response = Mock(url="https://127.0.0.1:14440/", ok=True)
            response.request.method = "POST"
            callbacks["response"](response)
        page.goto.side_effect = interrupt_script
        prepare_inquiry(page, agent=True)
        page.reload.assert_called_once_with(wait_until="domcontentloaded")
        page.locator.return_value.locator.return_value.fill.assert_not_called()
