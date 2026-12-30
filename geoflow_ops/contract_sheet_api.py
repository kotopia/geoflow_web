"""Read-only contract export for the existing Google Sheets integration."""
from __future__ import annotations

import logging
import os
import secrets

from django.conf import settings
from django.db import connections, transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from control.models import GroupDBConfig
from control.services.tenant_db_secret_resolver import resolve_tenant_db_password

from .models import Contract, Project


logger = logging.getLogger(__name__)
_ENABLED_VALUES = {"1", "true", "yes", "y", "on"}


def _enabled() -> bool:
    return os.getenv("TEMP_CONTRACT_LIST_API_ENABLED", "0").strip().lower() in _ENABLED_VALUES


def _authorized(request) -> bool:
    expected = os.getenv("TEMP_CONTRACT_LIST_API_KEY", "").strip()
    provided = request.headers.get("X-GeoFlow-Temp-Key", "").strip()
    return bool(
        expected and provided
        and secrets.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))
    )


def _ensure_configured_tenant_connection() -> str:
    """Resolve only the active group selected by operator configuration.

    This service credential is independent of browser identity and cannot
    select a tenant from the request, query string or session.
    """
    central = getattr(settings, "CENTRAL_DB_ALIAS", "default")
    group_code = os.getenv("TEMP_CONTRACT_LIST_GROUP_CODE", "").strip()
    if not group_code:
        raise RuntimeError("Contract export group is not configured")

    config = (
        GroupDBConfig.objects.using(central)
        .select_related("group")
        .get(group__code=group_code, group__status="active")
    )
    alias = str(config.db_alias or "").strip()
    if not alias or alias == central or alias != config.db_alias:
        raise RuntimeError("Invalid contract export database alias")

    target = {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": config.db_name,
        "USER": config.db_user,
        "HOST": config.db_host,
        "PORT": config.db_port,
    }
    if any(value is None or not str(value).strip() for value in (*target.values(), config.db_password)):
        raise RuntimeError("Incomplete contract export database configuration")

    registry = connections.settings
    if alias in registry:
        # Never reuse an alias that no longer matches the central configuration.
        if any(str(registry[alias].get(key)) != str(value) for key, value in target.items()):
            raise RuntimeError("Contract export database registration mismatch")
        connections[alias]
        return alias

    base = registry[central]
    database = dict(base)
    database.update(
        **target,
        PASSWORD=resolve_tenant_db_password(config.db_password),
        OPTIONS=dict(base.get("OPTIONS", {})),
        ATOMIC_REQUESTS=False,
        CONN_MAX_AGE=0,
        CONN_HEALTH_CHECKS=False,
        AUTOCOMMIT=True,
    )
    registry[alias] = database
    if settings.DATABASES is not registry:
        settings.DATABASES[alias] = database
    try:
        connections[alias]
    except Exception:
        registry.pop(alias, None)
        if settings.DATABASES is not registry:
            settings.DATABASES.pop(alias, None)
        raise
    return alias


def _project_payload(project: Project) -> dict:
    return {
        "id": project.id,
        "code": project.code,
        "name": project.name,
        "start_date": project.start_date,
        "end_date": project.end_date,
        "status": project.status,
        "description": project.description,
        "org_unit_id": project.org_unit_id,
        "ext": project.ext,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


def _contract_payload(contract: Contract, projects: list[Project]) -> dict:
    primary_project = projects[0] if projects else None
    return {
        "contract_id": contract.id,
        "legacy_id": contract.legacy_id,
        "contract_code": contract.code,
        "contract_name": contract.name,
        "project_id": primary_project.id if primary_project else None,
        "project_code": primary_project.code if primary_project else None,
        "project_name": primary_project.name if primary_project else None,
        "project_codes": [project.code for project in projects if project.code],
        "start_date": contract.start_date,
        "end_date": contract.end_date,
        "amount": contract.amount,
        "status": contract.status,
        "kind": contract.kind,
        "division": contract.division,
        "client_id": contract.client_id,
        "client_name": contract.client.name if contract.client_id and contract.client else None,
        "sub_client_id": contract.sub_client_id,
        "sub_client_name": (
            contract.sub_client.name
            if contract.sub_client_id and contract.sub_client
            else None
        ),
        "org_unit_id": contract.org_unit_id,
        "org_unit_name": (
            contract.org_unit.name
            if contract.org_unit_id and contract.org_unit
            else None
        ),
        "description": contract.description,
        "ext": contract.ext,
        "created_at": contract.created_at,
        "updated_at": contract.updated_at,
        "projects": [_project_payload(project) for project in projects],
    }


def _read_contract_rows(alias: str) -> list[dict]:
    # Set PostgreSQL transaction protection before any tenant data read.
    # QuerySets use the exact configured alias; related rows are loaded by joins.
    with transaction.atomic(using=alias):
        with connections[alias].cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        contracts = list(
            Contract.objects.using(alias)
            .select_related("client", "sub_client", "org_unit")
            .order_by("code", "name", "id")
        )
        projects_by_contract = {contract.id: [] for contract in contracts}
        if projects_by_contract:
            projects = (
                Project.objects.using(alias)
                .filter(contract_id__in=list(projects_by_contract))
                .order_by("contract_id", "code", "name", "id")
            )
            for project in projects:
                projects_by_contract[project.contract_id].append(project)

        return [
            _contract_payload(contract, projects_by_contract[contract.id])
            for contract in contracts
        ]


@never_cache
@require_GET
def contract_list(request):
    """Keep the existing Sheets URL, header and flat JSON-array response."""
    if not _enabled():
        return JsonResponse({"detail": "Not found."}, status=404)
    if not _authorized(request):
        return JsonResponse({"detail": "Forbidden."}, status=403)

    try:
        rows = _read_contract_rows(_ensure_configured_tenant_connection())
        return JsonResponse(rows, safe=False, json_dumps_params={"ensure_ascii": False})
    except Exception:
        # Database exceptions may contain connection or data details.
        logger.warning("Contract Sheets export unavailable")
        return JsonResponse({"detail": "Contract integration unavailable."}, status=503)
