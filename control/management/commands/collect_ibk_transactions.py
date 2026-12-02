import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError

from control.services.gis_admin import tenant_cursor
from geoflow_ops.services.ibk_collector import account_owner, collect, ledger_entries, record_entries, LedgerOverlap, InquiryFailure
from geoflow_ops.services.ibk_config import configured_group, unseal


class Command(BaseCommand):
    help = "IBK 수집 요청과 매일 18시 예약을 처리합니다."

    def handle(self, *args, **options):
        group = configured_group()
        token = str(uuid4())
        with tenant_cursor(group, write=True) as cur:
            cur.execute("""UPDATE fin.ibk_collection SET run_id=NULL,daily=false,status='수집 중단'
                WHERE run_id IS NOT NULL AND attempted_at < now()-interval '10 minutes'""")
            cur.execute("""UPDATE fin.ibk_collection SET run_id=%s,attempted_at=now(),status='수집 중'
                WHERE run_id IS NULL AND (status='요청 대기' OR
                (daily AND (now() AT TIME ZONE 'Asia/Seoul')::time >= time '18:00'
                AND (attempted_at IS NULL OR (attempted_at AT TIME ZONE 'Asia/Seoul')::date
                < (now() AT TIME ZONE 'Asia/Seoul')::date)))
                RETURNING account_id,org_id,credentials,start_date""", [token])
            job = cur.fetchone()
        if not job:
            return
        stage = "조회정보 확인 실패"
        try:
            account, org, ciphertext, since = job
            credentials = unseal(group, account, org, ciphertext)
            with tenant_cursor(group) as cur:
                if account_owner(cur, account, credentials[0]) != org:
                    raise ValueError
            stage = "IBK 조회 브라우저 시작 실패"
            if os.environ.get("GEOFLOW_IBK_IMAGE_TAG"):
                launcher = Path(__file__).resolve().parents[3] / "deploy/ibk/run.sh"
                proc = subprocess.run(
                    ["/bin/sh", str(launcher), "collect"], input=json.dumps(credentials),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=260,
                )
                if proc.returncode == 4:
                    raise InquiryFailure(json.loads(proc.stdout)["status"])
                if proc.returncode:
                    raise InquiryFailure("IBK 전용 컨테이너 조회 실패")
                rows = json.loads(proc.stdout)
            else:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as driver:
                    browser = driver.chromium.launch(chromium_sandbox=True)
                    page = browser.new_page(service_workers="block")
                    stage = "IBK 조회 화면 처리 실패"
                    rows = collect(page, *credentials)
                    browser.close()
            stage = "IBK 거래일시·금액 판독 실패"
            entries = list(ledger_entries(rows, account, since))
            stage = "입출금대장 반영 실패"
            with tenant_cursor(group, write=True) as cur:
                cur.execute("SELECT 1 FROM fin.ibk_collection WHERE run_id=%s FOR UPDATE", [token])
                if not cur.fetchone() or account_owner(cur, account, credentials[0], lock=True) != org:
                    raise ValueError
                new, dup = record_entries(cur, account, org, entries, apply=True)
                cur.execute("""UPDATE fin.ibk_collection SET run_id=NULL,status='완료',success_at=now(),
                            inserted=%s,duplicates=%s WHERE run_id=%s""", [new,dup,token])
        except Exception as exc:
            if isinstance(exc, InquiryFailure):
                stage = str(exc)
            elif isinstance(exc, LedgerOverlap):
                stage = "기존 수기·엑셀 거래 중복 확인 필요"
            with tenant_cursor(group, write=True) as cur:
                cur.execute("UPDATE fin.ibk_collection SET status=%s,daily=false,run_id=NULL WHERE run_id=%s",
                            [stage,token])
            raise CommandError(stage) from None
