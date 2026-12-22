from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase

from . import finance_security_views as views
from .services import finance_card_numbers as numbers


class CardNumberTests(SimpleTestCase):
    @patch.object(numbers, "key_id", return_value="")
    def test_missing_key_allows_only_suffix_or_unchanged(self, key):
        encode = numbers.encode_number
        self.assertEqual(encode("tenant", "id", ""), (None, None))
        self.assertEqual(encode("tenant", "id", "0001"), ("•••• 0001", None))
        with self.assertRaises(numbers.CardKeyUnavailable):
            encode("tenant", "id", "0000000000000001")
        for invalid in ("123", "12345", "invalid"):
            with self.assertRaises(ValueError):
                encode("tenant", "id", invalid)

    @patch.object(numbers, "key_id", return_value="key")
    @patch.object(numbers.boto3, "client")
    def test_kms_record_binding(self, client, key):
        kms = client.return_value
        kms.encrypt.return_value = {"CiphertextBlob": b"opaque"}
        kms.decrypt.return_value = {"Plaintext": b"0000000000000001"}
        result = numbers.encode_number("a", "b", "0000-0000-0000-0001")
        self.assertEqual(result, ("•••• 0001", b"opaque"))
        self.assertEqual(numbers.reveal_number("a", "b", result[1]), "0000000000000001")
        context = {"purpose": "finance-card", "tenant": "a", "card": "b"}
        for method in (kms.encrypt, kms.decrypt):
            self.assertEqual(method.call_args.kwargs["EncryptionContext"], context)
            self.assertEqual(method.call_args.kwargs["KeyId"], "key")

    @patch.object(views, "_require_write", return_value="tenant")
    @patch.object(views, "gf_has_role", return_value=False)
    def test_card_reveal_requires_admin_even_with_write_access(self, role, access):
        request = RequestFactory().post("/")
        request.user = SimpleNamespace(is_authenticated=True)
        with self.assertRaises(PermissionDenied):
            views.finance_number(request, "card", "id")
        role.assert_called_once_with(request, "tenant_admin")
