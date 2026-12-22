from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connections
from django.http import HttpResponseBadRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from control.gf_authz.permissions import gf_has_role

from .services import finance_card_numbers as numbers
from .services.finance_contracts import BILLING_PARTNER_SQL
from .finance_settlement import save_record
from . import views_finance
from . import finance_pages_v2
from . import finance_pages_v3
from . import finance_pages_v4
from . import finance_import_views_v5
from .services.finance_access import require_finance_access


def _require_view(request):
    return require_finance_access(request)


def _require_write(request):
    return require_finance_access(request, write=True)


def _require_tenant_admin(request):
    alias = _require_write(request)
    if not gf_has_role(request, "tenant_admin"):
        raise PermissionDenied("Tenant administrator permission required")
    return alias


def _code_for_system_key(alias, system_key):
    with connections[alias].cursor() as cur:
        cur.execute("SELECT code FROM ops.settings_nodes WHERE system_key=%s AND active=true LIMIT 1", [system_key])
        row = cur.fetchone()
    return row[0] if row else None


def _active_reference_code(alias, field_ref, code):
    if not code:
        return False
    with connections[alias].cursor() as cur:
        cur.execute(
            """
            SELECT 1
              FROM ops.settings_nodes category
              JOIN ops.settings_nodes value ON value.parent_id=category.id
             WHERE category.field_ref=%s AND value.code=%s
               AND value.node_type='value' AND value.active=true
             LIMIT 1
            """,
            [field_ref, code],
        )
        return bool(cur.fetchone())


def _validate_reference(alias, request, field_ref, post_name):
    code = str(request.POST.get(post_name) or "").strip()
    if code and not _active_reference_code(alias, field_ref, code):
        return HttpResponseBadRequest("환경설정에서 사용할 수 없는 참조값입니다.")
    return None


def _linked_org_id(alias, table, record_id, org_column):
    value = str(record_id or "").strip()
    if not value:
        return None
    with connections[alias].cursor() as cur:
        cur.execute(f"SELECT {org_column}::text FROM {table} WHERE id=%s LIMIT 1", [value])
        row = cur.fetchone()
    return row[0] if row and row[0] else None


def _apply_contract_defaults(alias, request, *, suggest_partner=True):
    contract_id = str(request.POST.get("contract_id") or "").strip()
    if not finance_pages_v2._uuid(contract_id):
        return
    with connections[alias].cursor() as cur:
        cur.execute(f"SELECT ({BILLING_PARTNER_SQL})::text,org_unit_id::text FROM ctr.contracts c WHERE id=%s LIMIT 1", [contract_id])
        row = cur.fetchone()
    if not row:
        return
    post = request.POST.copy()
    if suggest_partner and not str(post.get("partner_id") or "").strip() and row[0]:
        post["partner_id"] = row[0]
    if not str(post.get("my_org_unit_id") or "").strip() and row[1]:
        post["my_org_unit_id"] = row[1]
    request._post = post


def _validate_contract_account_org(alias, request):
    contract_id = str(request.POST.get("contract_id") or "").strip()
    account_id = str(request.POST.get("account_id") or "").strip()
    org = str(request.POST.get("my_org_unit_id") or "").strip()
    if any(value and not finance_pages_v2._uuid(value) for value in (contract_id, account_id, org)):
        return HttpResponseBadRequest("계약, 계좌, 귀속회사를 확인하세요.")
    contract_org = _linked_org_id(alias, "ctr.contracts", contract_id, "org_unit_id")
    account_org = _linked_org_id(alias, "fin.accounts", account_id, "my_org_unit_id")
    if (contract_id and not contract_org) or (account_id and not account_org):
        return HttpResponseBadRequest("계약 또는 계좌의 귀속회사를 확인하세요.")
    if org and any(value and value != org for value in (contract_org, account_org)):
        return HttpResponseBadRequest("귀속회사와 일치하는 계약·계좌를 선택하거나 기존 선택을 해제하세요.")
    if contract_org and account_org and contract_org != account_org:
        return HttpResponseBadRequest("선택한 계약의 귀속회사와 계좌의 귀속회사가 다릅니다.")
    return None


@login_required
@require_GET
def finance_page(request):
    _require_view(request)
    return finance_pages_v4.finance_section(request, "claims")


@login_required
@require_GET
def finance_claims(request):
    _require_view(request)
    return finance_pages_v4.finance_section(request, "claims")


@login_required
@require_GET
def finance_invoices(request):
    _require_view(request)
    return finance_pages_v4.finance_section(request, "invoices")


@login_required
@require_GET
def finance_payments(request):
    _require_view(request)
    return finance_pages_v4.finance_section(request, "payments")


@login_required
@require_GET
def finance_ledger(request):
    _require_view(request)
    return finance_pages_v4.finance_section(request, "ledger")


@login_required
@require_GET
def finance_balance(request):
    _require_view(request)
    from django.shortcuts import redirect
    from django.urls import reverse
    return redirect(reverse("tenant:finance_claims") + "?outstanding=1")


@login_required
@require_GET
def finance_settings(request):
    _require_view(request)
    return finance_pages_v3.settings_page(request)


@login_required
@require_GET
def finance_trash(request):
    _require_view(request)
    return finance_pages_v3.trash_page(request)


@login_required
@require_GET
def finance_org_options(request):
    _require_view(request)
    return finance_pages_v4.org_options(request)


@login_required
@require_GET
def finance_contract_defaults(request, contract_id):
    _require_view(request)
    return finance_pages_v3.contract_defaults(request, contract_id)


@xframe_options_sameorigin
@require_http_methods(["GET", "POST"])
def finance_import_frame(request):
    return finance_import_views_v5.finance_import(request)


@login_required
@require_POST
def claim_save(request):
    alias = _require_write(request)
    _apply_contract_defaults(alias, request)
    for field_ref, post_name in (("finance.claim_type", "claim_type"), ("finance.claim_status", "status")):
        error = _validate_reference(alias, request, field_ref, post_name)
        if error:
            return error
    return save_record(request, alias, "claim", finance_pages_v2.claim_save)


@login_required
@require_POST
def invoice_save(request):
    alias = _require_write(request)
    _apply_contract_defaults(alias, request)
    for field_ref, post_name in (("finance.invoice_type", "invoice_type"), ("finance.invoice_status", "status")):
        error = _validate_reference(alias, request, field_ref, post_name)
        if error:
            return error
    org_error = _validate_contract_account_org(alias, request)
    if org_error:
        return org_error
    invoice_type = str(request.POST.get("invoice_type") or "").strip()
    if not invoice_type:
        return HttpResponseBadRequest("매입·매출 구분을 선택하세요.")
    claim_id = str(request.POST.get("claim_id") or "").strip()
    payment_id = str(request.POST.get("payment_request_id") or "").strip()
    sales_code = _code_for_system_key(alias, "finance.value.invoice_type.sales")
    purchase_code = _code_for_system_key(alias, "finance.value.invoice_type.purchase")
    if invoice_type == sales_code and payment_id:
        return HttpResponseBadRequest("매출 세금계산서는 지급건에 연결할 수 없습니다.")
    if invoice_type == purchase_code and claim_id:
        return HttpResponseBadRequest("매입 세금계산서는 청구건에 연결할 수 없습니다.")
    return save_record(request, alias, "invoice", finance_pages_v2.invoice_save)


@login_required
@require_POST
def payment_request_save(request):
    alias = _require_write(request)
    _apply_contract_defaults(alias, request)
    for field_ref, post_name in (("finance.payment_status", "status"), ("finance.transaction_category", "category_code")):
        error = _validate_reference(alias, request, field_ref, post_name)
        if error:
            return error
    return save_record(request, alias, "payment", finance_pages_v2.payment_save)


@login_required
@require_POST
def transaction_save(request):
    alias = _require_write(request)
    if "attribution" in request.POST:
        post = request.POST.copy()
        value = post["attribution"]
        if value not in ("", "office") and not finance_pages_v2._uuid(value):
            return HttpResponseBadRequest("귀속 계약을 확인하세요.")
        post["contract_id"] = "" if value == "office" else value
        post["office_common"] = "1" if value == "office" else "0"
        request._post = post
    _apply_contract_defaults(alias, request, suggest_partner=False)
    for field_ref, post_name in (
        ("finance.transaction_type", "transaction_type"),
        ("finance.transaction_category", "category_code"),
        ("finance.evidence_type", "evidence_type"),
    ):
        error = _validate_reference(alias, request, field_ref, post_name)
        if error:
            return error
    org_error = _validate_contract_account_org(alias, request)
    if org_error:
        return org_error
    transaction_type = str(request.POST.get("transaction_type") or "").strip()
    if not transaction_type:
        return HttpResponseBadRequest("입금·출금 구분을 선택하세요.")
    claim_id = str(request.POST.get("claim_id") or "").strip()
    payment_id = str(request.POST.get("payment_request_id") or "").strip()
    incoming_code = _code_for_system_key(alias, "finance.value.transaction_type.in")
    outgoing_code = _code_for_system_key(alias, "finance.value.transaction_type.out")
    if transaction_type == incoming_code and payment_id:
        return HttpResponseBadRequest("입금은 지급건에 연결할 수 없습니다.")
    if transaction_type == outgoing_code and claim_id:
        return HttpResponseBadRequest("출금은 청구건에 연결할 수 없습니다.")
    return save_record(request, alias, "transaction", finance_pages_v2.transaction_save)


@login_required
@require_POST
@never_cache
@sensitive_variables()
def finance_number(request, kind, record_id):
    alias = _require_write(request)
    if kind == "card":
        if not gf_has_role(request, "tenant_admin"):
            raise PermissionDenied
        sql = "SELECT number_ciphertext FROM fin.cards WHERE id=%s AND NOT is_deleted"
    elif kind == "account":
        sql = "SELECT account_number FROM fin.accounts WHERE id=%s AND NOT is_deleted"
    else:
        return HttpResponseBadRequest()
    with connections[alias].cursor() as cur:
        cur.execute(sql, [record_id])
        row = cur.fetchone()
    if not row or not row[0]:
        return JsonResponse({"error": "저장된 번호가 없습니다."}, status=404)
    try:
        value = numbers.reveal_number(alias, record_id, row[0]) if kind == "card" else row[0]
    except numbers.CardKeyUnavailable:
        return JsonResponse({"error": "전체 번호를 조회할 수 없습니다."}, status=503)
    return JsonResponse({"number": value})


@login_required
@require_POST
@sensitive_post_parameters()
def account_save(request):
    _require_write(request)
    return finance_pages_v3.account_save(request)


@login_required
@require_POST
@sensitive_post_parameters()
def card_save(request):
    _require_write(request)
    return finance_pages_v3.card_save(request)


@login_required
@require_POST
def account_delete(request, record_id):
    _require_write(request)
    return finance_pages_v3.account_delete(request, record_id)


@login_required
@require_POST
def card_delete(request, record_id):
    _require_write(request)
    return finance_pages_v3.card_delete(request, record_id)


@login_required
@require_POST
def record_soft_delete(request, kind, record_id):
    _require_write(request)
    return finance_pages_v3.record_soft_delete(request, kind, record_id)


@login_required
@require_POST
def record_restore(request, kind, record_id):
    _require_write(request)
    return finance_pages_v3.record_restore(request, kind, record_id)


@login_required
@require_POST
def record_hard_delete(request, kind, record_id):
    _require_tenant_admin(request)
    return finance_pages_v3.record_hard_delete(request, kind, record_id)


@login_required
@require_GET
def contract_finance_summary(request, contract_id):
    _require_view(request)
    return views_finance.contract_finance_summary(request, contract_id)


@login_required
@require_POST
def transaction_memo(request, record_id):
    from django.utils.dateparse import parse_datetime

    alias = _require_write(request)
    try:
        version = parse_datetime(request.POST.get("version", ""))
    except ValueError:
        version = None
    if not version or "memo" not in request.POST:
        return JsonResponse({"error": "거래 정보와 메모를 확인하세요."}, status=400)
    with connections[alias].cursor() as cur:
        cur.execute("""UPDATE fin.transactions SET memo=NULLIF(%s,''),updated_at=clock_timestamp()
                       WHERE id=%s AND updated_at=%s AND NOT is_deleted RETURNING updated_at""",
                    [request.POST["memo"], record_id, version])
        saved = cur.fetchone()
    if not saved:
        return JsonResponse({"error": "거래가 변경되었습니다. 새로고침 후 확인하세요."}, status=409)
    return JsonResponse({"version": saved[0].isoformat()})


@login_required
@require_POST
def classify_transactions(request):
    from uuid import UUID
    from django.db import transaction
    from django.shortcuts import redirect

    alias = _require_write(request)
    category = request.POST.get("category_code")
    if not _active_reference_code(alias, "finance.transaction_category", category):
        return HttpResponseBadRequest("분류를 선택하세요.")
    try:
        selected = {UUID(value) for value in request.POST.getlist("record")}
    except ValueError:
        return HttpResponseBadRequest("선택한 거래를 확인하세요.")
    if not selected:
        return HttpResponseBadRequest("거래를 하나 이상 선택하세요.")
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute("""SELECT id FROM fin.transactions WHERE id=ANY(%s::uuid[]) AND NOT is_deleted
                       ORDER BY id FOR UPDATE""",[list(map(str,selected))])
        if {r[0] for r in cur.fetchall()} != selected:
            return HttpResponseBadRequest("거래가 변경되었습니다. 목록을 다시 확인하세요.")
        cur.execute("SELECT 1 FROM fin.transaction_parts WHERE transaction_id=ANY(%s::uuid[]) LIMIT 1",
                    [list(map(str, selected))])
        if cur.fetchone():
            return HttpResponseBadRequest("분할 거래는 금액 분할 화면에서 수정하세요.")
        cur.execute("UPDATE fin.transactions SET category_code=%s,updated_at=now() WHERE id=ANY(%s::uuid[])",
                    [category,list(map(str,selected))])
    return redirect("tenant:finance_ledger")


@login_required
@require_POST
def category_reporting_save(request):
    from django.shortcuts import redirect
    from .services.ledger_reporting import category_rules

    alias = _require_tenant_admin(request)
    category = request.POST.get("category")
    treatment = request.POST.get("treatment")
    if treatment not in ("income", "expense", "exclude", "") or not any(
        rule["id"] == category for rule in category_rules(alias)
    ):
        return HttpResponseBadRequest("분류와 집계 기준을 확인하세요.")
    from .services.finance_categories import set_treatment
    with connections[alias].cursor() as cur:
        set_treatment(cur,category,treatment)
    return redirect("tenant:finance_ledger")
