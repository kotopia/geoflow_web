import os
from . import views_saved_filters, contract_sheet_api
from django.urls import path
from . import views_contracts, views_projects, views_employees, views_catalog, views_myinfo, views_uploads, views_events, views_workboard, views_contract_access, views_calendar
from . import security_views, upload_guard_views, employee_security_views, event_security_views, settings_security_views, myinfo_security_views, finance_security_views, finance_attachment_views, finance_documents_views
from .bids import security_views as bid_security_views
from .views_home_security import tenant_home

app_name = "tenant"

from . import finance_settlement, finance_ledger_tools, finance_overview
from .finance_contract_settlement import contract_settlement

from .finance_clobe import clobe_finance, check_clobe, diagnose_clobe
urlpatterns = [
    path("contracts/<uuid:contract_id>/settlement/", contract_settlement, name="contract_settlement"),
    path("finance/overview/", finance_overview.overview, name="finance_overview"),
    path("contracts/<uuid:contract_id>/finance/", finance_overview.contract_finance, name="contract_finance"),
    path("finance/ledger/<uuid:record_id>/memo/", finance_security_views.transaction_memo, name="finance_transaction_memo"),
    path("finance/ledger/rules/", finance_ledger_tools.rule_save, name="finance_rule_save"),
    path("finance/ledger/<uuid:record_id>/split/", finance_ledger_tools.split_transaction, name="finance_split"),
    path("finance/ledger/reporting/", finance_security_views.category_reporting_save, name="finance_category_reporting"),
    path("finance/ledger/classify/", finance_security_views.classify_transactions, name="finance_classify"),
    path("finance/link/<str:kind>/<uuid:record_id>/", finance_settlement.reconcile, name="finance_reconcile"),
    path("finance/claims/new/", finance_settlement.claim_detail, name="finance_claim_create"),
    path("finance/claims/<uuid:record_id>/", finance_settlement.claim_detail, name="finance_claim_detail"),
    path("finance/claims/<uuid:record_id>/document/<str:kind>/", finance_settlement.claim_document, name="finance_claim_document"),
    path('', tenant_home, name='home'),
    path('calendar/', views_calendar.calendar_page, name='calendar'),
    path('api/calendar/events/', views_calendar.calendar_events, name='calendar_events'),

    path('bids/', bid_security_views.notice_list, name='bid_notice_list'),
    path('bids/<uuid:notice_id>/progress/', bid_security_views.progress_save, name='bid_progress_save'),
    path('bids/personal/', bid_security_views.personal_save, name='bid_personal_save'),
    path('bids/settings/', bid_security_views.settings_page, name='bid_settings'),
    path('bids/settings/filter/save/', bid_security_views.filter_value_save, name='bid_filter_save'),
    path('bids/settings/keyword/save/', bid_security_views.keyword_save, name='bid_keyword_save'),
    path('bids/<uuid:notice_id>/detail/', bid_security_views.notice_detail, name='bid_notice_detail'),
    path('bids/<uuid:notice_id>/review/', bid_security_views.review_save, name='bid_review_save'),
    path('bids/sync/', bid_security_views.sync_now, name='bid_sync'),

    path('contracts/saved-filters/', views_saved_filters.contract_saved_filters, name='contract_saved_filters'),
    path('contracts/', security_views.contract_list, name='contract_list'),
    path("contracts/new/", security_views.contract_create, name="contract_create"),
    path("contracts/<uuid:pk>/", security_views.contract_detail, name="contract_detail"),
    path("contracts/<uuid:pk>/json/", security_views.contract_json, name="contract_json"),
    path("contracts/<uuid:contract_id>/finance-summary/", finance_security_views.contract_finance_summary, name="contract_finance_summary"),
    path("contracts/<uuid:contract_id>/document-access/request/", views_contract_access.request_contract_document_access, name="contract_document_access_request"),
    path("contracts/document-access/<uuid:request_id>/decide/", views_contract_access.decide_contract_document_access, name="contract_document_access_decide"),

    path('partners/', security_views.partner_list, name='partner_list'),
    path("partners/new/", security_views.partner_create, name="partner_create"),
    path('partners/<uuid:pk>/', security_views.partner_detail, name='partner_detail'),
    path('partners/<uuid:pk>/json/', security_views.partner_json, name='partner_detail_json'),
    path('partners/options/', security_views.partner_options, name='partner_options'),

    path("finance/", finance_security_views.finance_page, name="finance_page"),
    path("finance/claims/", finance_security_views.finance_claims, name="finance_claims"),
    path("finance/invoices/", finance_security_views.finance_invoices, name="finance_invoices"),
    path("finance/payments/", finance_security_views.finance_payments, name="finance_payments"),
    path("finance/clobe/", clobe_finance, name="finance_clobe"),
    path("finance/clobe/diagnose/", diagnose_clobe, name="finance_clobe_diagnose"),
    path("finance/clobe/check/<uuid:record_id>/", check_clobe, name="finance_clobe_check"),
    path("finance/ledger/", finance_security_views.finance_ledger, name="finance_ledger"),
    path("finance/balance/", finance_security_views.finance_balance, name="finance_balance"),
    path("finance/settings/", finance_security_views.finance_settings, name="finance_settings"),
    path("finance/trash/", finance_security_views.finance_trash, name="finance_trash"),
    path("finance/org-options/", finance_security_views.finance_org_options, name="finance_org_options"),
    path("finance/contracts/<uuid:contract_id>/defaults/", finance_security_views.finance_contract_defaults, name="finance_contract_defaults"),
    path("finance/import/", finance_security_views.finance_import_frame, name="finance_import"),
    path("finance/documents/", finance_documents_views.finance_documents, name="finance_documents"),
    path("finance/attachments/presign/", finance_attachment_views.finance_attachment_presign, name="finance_attachment_presign"),
    path("finance/attachments/commit/", finance_attachment_views.finance_attachment_commit, name="finance_attachment_commit"),
    path("finance/attachments/<str:record_type>/<uuid:record_id>/download/", finance_attachment_views.finance_attachment_download, name="finance_attachment_download"),
    path("finance/claims/save/", finance_security_views.claim_save, name="finance_claim_save"),
    path("finance/invoices/save/", finance_security_views.invoice_save, name="finance_invoice_save"),
    path("finance/payment-requests/save/", finance_security_views.payment_request_save, name="finance_payment_request_save"),
    path("finance/transactions/save/", finance_security_views.transaction_save, name="finance_transaction_save"),
    path("finance/number/<str:kind>/<uuid:record_id>/", finance_security_views.finance_number, name="finance_number"),
    path("finance/accounts/save/", finance_security_views.account_save, name="finance_account_save"),
    path("finance/accounts/<uuid:record_id>/delete/", finance_security_views.account_delete, name="finance_account_delete"),
    path("finance/cards/save/", finance_security_views.card_save, name="finance_card_save"),
    path("finance/cards/<uuid:record_id>/delete/", finance_security_views.card_delete, name="finance_card_delete"),
    path("finance/<str:kind>/<uuid:record_id>/delete/", finance_security_views.record_soft_delete, name="finance_record_delete"),
    path("finance/<str:kind>/<uuid:record_id>/restore/", finance_security_views.record_restore, name="finance_record_restore"),
    path("finance/<str:kind>/<uuid:record_id>/purge/", finance_security_views.record_hard_delete, name="finance_record_purge"),

    path("catalog/board/", security_views.catalog_board, name="catalog_board"),

    path("projects/", security_views.project_list, name="project_list"),
    path("projects/new/", security_views.project_create, name="project_create"),
    path("projects/<uuid:pk>/", security_views.project_detail, name="project_detail"),
    path("projects/<uuid:pk>/json/", security_views.project_json, name="project_detail_json"),
    path("projects/<uuid:pk>/members/", security_views.project_members_panel, name="project_members_panel"),
    path("projects/<uuid:pk>/members/save/", security_views.project_member_save, name="project_member_save"),
    path("projects/<uuid:pk>/members/<uuid:member_id>/revoke/", security_views.project_member_revoke, name="project_member_revoke"),
    path("projects/<uuid:pk>/summary/", security_views.project_summary, name="project_summary"),
    path("projects/<uuid:pk>/summary-save/", security_views.project_summary_save, name="project_summary_save"),
    path("projects/<uuid:pk>/scope-modal/", security_views.project_scope_modal, name="project_scope_modal"),
    path("projects/<uuid:pk>/scope-save/", security_views.project_scope_save, name="project_scope_save"),
    path("projects/<uuid:pk>/scope-summary/", security_views.project_scope_summary, name="project_scope_summary"),
    path("projects/<uuid:pk>/scope-data/", security_views.project_scope_data, name="project_scope_data"),

    path("api/temp/contracts/", contract_sheet_api.contract_list, name="temp_contract_list"),
    path("api/projects/mine/", security_views.my_projects_api, name="my_projects_api"),
    path("api/projects/<uuid:pk>/access/", security_views.project_access_api, name="project_access_api"),

    path("employees/", employee_security_views.employee_list, name="employees_list"),
    path("employees/me/", employee_security_views.employee_me, name="employees_me"),
    path("employees/new/", employee_security_views.employee_create, name="employees_create"),
    path("employees/<uuid:emp_id>/", employee_security_views.employee_detail, name="employees_detail"),
    path("employees/<uuid:emp_id>/delete/", employee_security_views.employee_soft_delete, name="employees_soft_delete"),
    path("employees/<uuid:emp_id>/restore/", employee_security_views.employee_restore, name="employees_restore"),
    path("employees/<uuid:emp_id>/request-role/", employee_security_views.employee_role_request, name="employees_request_role"),
    path("employees/<uuid:emp_id>/history/save/", employee_security_views.employee_history_save, name="employee_history_save"),
    path("employees/<uuid:emp_id>/history/<str:section>/<uuid:record_id>/attachments/presign/", employee_security_views.employee_history_attachment_presign, name="employee_history_attachment_presign"),
    path("employees/<uuid:emp_id>/history/<str:section>/<uuid:record_id>/attachments/commit/", employee_security_views.employee_history_attachment_commit, name="employee_history_attachment_commit"),
    path("api/hr/options/<str:category>/", employee_security_views.hr_options, name="hr_options"),

    path("settings/", settings_security_views.settings_page, name="settings_page"),
    path("settings/node/save/", settings_security_views.settings_node_save, name="settings_node_save"),
    path("settings/department/save/", settings_security_views.department_save, name="settings_department_save"),

    path("myinfo/org-units/", security_views.orgunit_list, name="myinfo_orgunit_list"),
    path("myinfo/org-units/new/", security_views.orgunit_create, name="myinfo_orgunit_create"),
    path("myinfo/org-units/<uuid:pk>/", security_views.orgunit_detail, name="myinfo_orgunit_detail"),
    path("myinfo/org-units/<uuid:pk>/edit/", security_views.orgunit_update, name="myinfo_orgunit_update"),
    path("myinfo/org-units/<uuid:pk>/departments/save/", myinfo_security_views.orgunit_department_save, name="myinfo_department_save"),
    path("myinfo/org-units/<uuid:pk>/job-grades/save/", myinfo_security_views.job_grade_save, name="myinfo_job_grade_save"),
    path("myinfo/org-units/<uuid:pk>/job-positions/save/", myinfo_security_views.job_position_save, name="myinfo_job_position_save"),

    path("api/uploads/presign-put/", upload_guard_views.presign_put, name="upload_presign_put"),
    path("api/uploads/commit/", upload_guard_views.commit, name="upload_commit"),
    path("api/uploads/presign-get/<uuid:attachment_id>/", upload_guard_views.presign_get, name="upload_presign_get"),
    path("attachments/preview/<uuid:attachment_id>/", upload_guard_views.preview, name="upload_preview"),
    path("api/uploads/delete/<uuid:attachment_id>/", views_uploads.delete_attachment, name="upload_delete"),

    path("api/events/create/", event_security_views.event_create, name="event_create"),
    path("api/events/list/", event_security_views.event_list, name="event_list"),
    path("api/events/workflow-options/", event_security_views.workflow_options, name="event_workflow_options"),
    path("api/events/assignment-options/", views_workboard.assignment_options, name="event_assignment_options"),
    path("api/events/update/<uuid:event_id>/", event_security_views.event_update, name="event_update"),
    path("api/events/delete/<uuid:event_id>/", views_events.delete_event, name="event_delete"),
    path("events/ui/modal/", security_views.event_modal_ui, name="event_modal_ui"),
]

# Enable only after tenant migration 0086 has been applied.
if os.environ.get("GEOFLOW_ESTIMATES_ENABLED") == "1":
    from . import views_estimates

    urlpatterns += [
        path("estimates/", views_estimates.listing, name="estimate_list"),
        path("estimates/<uuid:org_id>/new/", views_estimates.editor, name="estimate_new"),
        path("estimates/<uuid:org_id>/<uuid:pk>/", views_estimates.editor, name="estimate_edit"),
        path("estimates/<uuid:org_id>/<uuid:pk>/<str:kind>/", views_estimates.document, name="estimate_document"),
    ]
