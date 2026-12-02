import json
import os
from uuid import UUID

from cryptography.fernet import Fernet


def configured_group():
    return str(UUID(os.environ["GEOFLOW_IBK_GROUP_ID"]))


def cipher():
    return Fernet(os.environ["GEOFLOW_IBK_KEY"].encode("ascii"))


def seal(group, account, org, credentials):
    payload = json.dumps([str(group), str(account), str(org), credentials])
    return cipher().encrypt(payload.encode()).decode()


def unseal(group, account, org, token):
    stored_group, stored_account, stored_org, values = json.loads(cipher().decrypt(token.encode()))
    if [stored_group, stored_account, stored_org] != list(map(str, (group, account, org))):
        raise ValueError("계좌 설정 불일치")
    return values
