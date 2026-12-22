"""Store only a masked label and a tenant/record-bound AWS KMS ciphertext."""
import os
import re

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from django.views.decorators.debug import sensitive_variables


class CardKeyUnavailable(Exception):
    pass


def key_id():
    return os.environ.get("FINANCE_CARD_KMS_KEY_ARN", "").strip()


def masked(value):
    digits = re.sub(r"[^0-9]", "", value or "")
    return "•••• " + digits[-4:] if len(digits) >= 4 else ""


@sensitive_variables()
def _crypt(alias, record_id, *, number=None, ciphertext=None):
    key = key_id()
    if not key:
        raise CardKeyUnavailable
    params = dict(KeyId=key, EncryptionContext={
        "purpose": "finance-card", "tenant": str(alias), "card": str(record_id),
    })
    try:
        client = boto3.client("kms")
        if number is not None:
            return client.encrypt(Plaintext=number.encode("ascii"), **params)["CiphertextBlob"]
        return client.decrypt(CiphertextBlob=bytes(ciphertext), **params)["Plaintext"].decode("ascii")
    except (BotoCoreError, ClientError, UnicodeError):
        raise CardKeyUnavailable from None


@sensitive_variables()
def encode_number(alias, record_id, value):
    compact = re.sub(r"[- ]", "", value.strip())
    if not compact:
        return None, None
    if re.fullmatch(r"[0-9]{4}", compact):
        return masked(compact), None
    if not re.fullmatch(r"[0-9]{12,19}", compact):
        raise ValueError
    return masked(compact), _crypt(alias, record_id, number=compact)


def reveal_number(alias, record_id, ciphertext):
    return _crypt(alias, record_id, ciphertext=ciphertext)
