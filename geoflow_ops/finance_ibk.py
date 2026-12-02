import re
from datetime import date
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connections, transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from control.gf_authz.permissions import gf_has_role
from control.models import GroupDBConfig
from .services.finance_access import require_finance_access, can_edit_finance
from .services.ibk_collector import check_credentials
from .services.ibk_config import cipher, configured_group, seal


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@sensitive_variables()
def collection(request):
    write = request.method == "POST"
    alias = require_finance_access(request, write=write)
    edit = can_edit_finance(request)
    admin = edit and gf_has_role(request, "tenant_admin")
    group = str(request.session.get("group_id") or "")
    template = "geoflow_ops/finance/ibk_collection.html"
    try:
        enabled = group == configured_group()
        if enabled:
            cipher()
            enabled = GroupDBConfig.objects.using("default").filter(
                group_id=group, db_alias=alias, group__status="active"
            ).exists()
    except (KeyError, ValueError):
        enabled = False
    if not enabled:
        if write:
            raise PermissionDenied
        return render(request, template, {"unavailable": True})
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        if write:
            action = request.POST.get("action")
            if action == "save":
                if not admin or not request.is_secure():
                    raise PermissionDenied
                try:
                    account = UUID(request.POST["account"])
                    since = date.fromisoformat(request.POST["since"])
                    cur.execute("""SELECT my_org_unit_id, account_number FROM fin.accounts WHERE
                        id=%s AND active AND NOT is_deleted AND currency='KRW' FOR SHARE""", [str(account)])
                    row = cur.fetchone()
                    if not row or not row[0]:
                        raise ValueError
                    number = re.sub(r"[-\s]", "", row[1] or "")
                    values = [number, request.POST["pin"], request.POST["business"]]
                    check_credentials(*values)
                except (KeyError, ValueError):
                    messages.error(request, "활성 원화 계좌와 조회정보, 시작일을 확인하세요.")
                    return redirect("tenant:finance_ibk")
                cur.execute("""INSERT INTO fin.ibk_collection
                    (account_id,org_id,credentials,start_date,daily) VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT (singleton) DO UPDATE SET account_id=excluded.account_id,
                    org_id=excluded.org_id, credentials=excluded.credentials, start_date=excluded.start_date,
                    daily=excluded.daily, status='준비',run_id=NULL,attempted_at=NULL,success_at=NULL,
                    inserted=NULL,duplicates=NULL WHERE fin.ibk_collection.run_id IS NULL""",
                    [str(account), str(row[0]), seal(group,account,row[0],values), since,
                     request.POST.get("daily") == "on"])
            elif action == "run":
                cur.execute("""UPDATE fin.ibk_collection SET status='요청 대기'
                    WHERE run_id IS NULL AND status <> '요청 대기'""")
            else:
                raise PermissionDenied
            if cur.rowcount:
                messages.success(request, "설정을 저장했습니다." if action == "save" else "서버에 수집을 요청했습니다.")
            else:
                messages.info(request, "계좌 설정과 현재 수집 상태를 확인하세요.")
            return redirect("tenant:finance_ibk")
        cur.execute("""SELECT b.account_id::text,a.account_name,b.start_date,b.daily,b.status,
            b.success_at,b.inserted,b.duplicates FROM fin.ibk_collection b JOIN fin.accounts a
            ON a.id=b.account_id""")
        state = cur.fetchone()
        accounts = []
        if admin:
            cur.execute("""SELECT a.id::text,o.name,a.bank_name,a.account_name
                FROM fin.accounts a JOIN ops.my_org_units o ON o.id=a.my_org_unit_id
                WHERE a.active AND NOT a.is_deleted AND a.currency='KRW' ORDER BY o.name,a.account_name""")
            accounts = cur.fetchall()
    return render(request, template, {"state":state,"accounts":accounts,"admin":admin,"edit":edit})
