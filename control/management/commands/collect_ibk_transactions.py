import json
import os
from datetime import date
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from control.services.gis_admin import tenant_cursor
from geoflow_ops.services.ibk_collector import (
    LedgerOverlap, account_owner, check_credentials, collect, ledger_entries, record_entries,
)


class Command(BaseCommand):
    help = "서버에서 IBK 주거래 계좌를 조회하고 입출금대장에 반영합니다."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="검증한 거래를 저장합니다.")

    def handle(self, *args, **options):
        stage = "서버 조회정보"
        try:
            config = json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "ibk.json").read_text())
            group, account = UUID(config["group_id"]), UUID(config["account_id"])
            since = date.fromisoformat(config["start_date"])
            credentials = [config[key] for key in ("account_number", "pin", "business_suffix")]
            check_credentials(*credentials)
            stage = "테넌트 및 계좌 연결"
            with tenant_cursor(group) as cursor:
                owner = account_owner(cursor, account, credentials[0])
            stage = "IBK 거래내역 조회"
            from playwright.sync_api import sync_playwright
            with sync_playwright() as driver:
                browser = driver.chromium.launch(chromium_sandbox=True)
                page = browser.new_page(service_workers="block")
                rows = collect(page, *credentials)
                browser.close()
            stage = "입출금대장 반영"
            entries = list(ledger_entries(rows, account, since))
            apply = options["apply"]
            with tenant_cursor(group, write=apply) as cursor:
                if account_owner(cursor, account, credentials[0], lock=apply) != owner:
                    raise ValueError("귀속회사 변경")
                new, duplicate = record_entries(cursor, account, owner, entries, apply=apply)
        except LedgerOverlap as exc:
            raise CommandError(str(exc)) from None
        except Exception:
            raise CommandError(f"{stage} 실패. 거래를 저장하지 않았습니다.") from None
        self.stdout.write(f"{'저장' if apply else '미리보기'} {new}건, 중복 {duplicate}건")
