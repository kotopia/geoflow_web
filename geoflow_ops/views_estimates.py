"""Tenant estimate and contract bill surfaces."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from control.gf_authz.permissions import gf_has_perm

from .forms import ContractForm
from .models import Contract, Estimate, EstimateRevision as Revision, MyOrgUnit, Partner
from .services import estimates as service, design_estimates as design
from .services.contract_access import can_read_contract_documents
from .services.entity_access import require_tenant_context, authorize_scope_read, authorize_scope_write
from .utils.ctr_utils import next_contract_code

ROOT = "geoflow_ops/estimates/"


def access(request, contract_id=None):
    alias = require_tenant_context(request)
    if not gf_has_perm(request, "contracts.view"):
        raise PermissionDenied
    if contract_id:
        authorize = authorize_scope_write if request.method == "POST" else authorize_scope_read
        if not authorize(request, alias, "contract", contract_id) or not can_read_contract_documents(
            alias, request, contract_id
        ):
            raise PermissionDenied
    elif not gf_has_perm(request, "contracts.edit"):
        raise PermissionDenied
    return alias


@login_required
@require_GET
def index(request):
    alias = access(request)
    qs = Estimate.objects.using(alias)
    q = request.GET.get("q", "").strip()[:160]
    sector = request.GET.get("sector", "")
    status = request.GET.get("status", "")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(client__name__icontains=q))
    if sector:
        qs = qs.filter(sector=sector)
    counts = dict(qs.values_list("status").annotate(Count("pk")))
    if status:
        qs = qs.filter(status=status)
    versions = Revision.objects.using(alias).filter(estimate_id=OuterRef("pk")).order_by("-seq")
    qs = (
        qs.select_related("client", "org_unit")
        .annotate(
            quote=Subquery(versions.filter(kind="quote").values("total")[:1]),
            design=Subquery(versions.filter(kind="design").values("total")[:1]),
        )
        .order_by("-updated_at", "id")
    )
    return render(
        request,
        ROOT + "list.html",
        dict(
            page=Paginator(qs, 20).get_page(request.GET.get("page")),
            q=q,
            sector=sector,
            status=status,
            total=sum(counts.values()),
            statuses=[(k, v, counts.get(k, 0)) for k, v in Estimate.STATUS],
        ),
    )


def destination(owner, revision):
    route = "tenant:contract_bills" if isinstance(owner, Contract) else "tenant:estimate_detail"
    url = reverse(route, args=[owner.pk])
    return url + ("?version=" + str(revision.pk) if revision else "")


def write(request, alias, pk, is_contract):
    actor = getattr(request.user, "username", None) or getattr(request.user, "email", None)
    if not actor:
        actor = str(getattr(request.user, "pk", "") or "")
    if not actor:
        raise PermissionDenied
    action = request.POST.get("action")
    if action == "transfer" and not gf_has_perm(request, "contracts.create"):
        raise PermissionDenied
    update = service.update_contract if is_contract else service.update_estimate
    try:
        owner, revision = update(alias, pk, request.POST, actor)
    except (Contract.DoesNotExist, Estimate.DoesNotExist):
        raise Http404
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)
    except IntegrityError:
        return JsonResponse(
            {"error": "중복된 번호나 이미 처리된 문서입니다. 새로고침 후 확인하세요."}, status=409
        )
    url = destination(owner, revision)
    if action == "transfer":
        url = reverse("tenant:contract_detail", args=[owner.pk]) + "#contract-bills-pane"
    return JsonResponse({"url": url})


def rate_sets(alias):
    """Reuse explicitly selected prior tenant rates; never infer official rates."""
    default = design.default_inputs()
    sets = [{k: default[k] for k in ("year", "rate_source", "rates")}]
    snapshots = (Revision.objects.using(alias).filter(
        kind="design", estimate_id__isnull=False, snapshot__design__schema=1
    ).order_by("-created_at").values_list("snapshot", flat=True)[:50])
    for snapshot in snapshots:
        inputs = snapshot["design"]["inputs"]
        rate_set = {k: inputs[k] for k in ("year", "rate_source", "rates")}
        if rate_set not in sets:
            sets.append(rate_set)
    return sets


def design_xlsx(snapshot):
    try:
        content = design.workbook(snapshot)
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=409)
    response = HttpResponse(content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="design-estimate.xlsx"'
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_http_methods(["GET", "POST"])
def workspace(request, pk=None, *, contract=False):
    alias = access(request, pk if contract else None)
    if request.method == "POST":
        if request.POST.get("action") in ("preview_gis", "preview_gis_xlsx"):
            if not gf_has_perm(request, "contracts.edit"):
                raise PermissionDenied
            if pk and not contract:
                owner = get_object_or_404(Estimate.objects.using(alias), pk=pk)
                if owner.contract_id:
                    raise PermissionDenied
            try:
                snapshot = service.calculate_gis(request.POST)
            except ValidationError as exc:
                return JsonResponse({"error": " ".join(exc.messages)}, status=400)
            if request.POST["action"] == "preview_gis_xlsx":
                return design_xlsx(snapshot)
            report = snapshot["design"]
            html = render_to_string(ROOT + "design_pages.html", {"report": report})
            return JsonResponse({"sheets": report["sheets"], "total": report["total"], "html": html})
        return write(request, alias, pk, contract)
    owner = (
        get_object_or_404(
            (Contract if contract else Estimate)
            .objects.using(alias)
            .select_related("client", "org_unit"),
            pk=pk,
        )
        if pk
        else None
    )
    qs = service.revisions(alias, owner).order_by("-created_at") if owner else Revision.objects.none()
    editable = gf_has_perm(request, "contracts.edit") and (contract or not pk or not owner.contract_id)
    current = service.latest(qs) if contract else None
    context = dict(
        owner=owner,
        contract=contract,
        editable=editable,
        current=current,
        today=timezone.localdate(),
        vat=service.VAT,
        versions=qs.defer("snapshot"),
        statuses=Estimate.STATUS,
        can_create=gf_has_perm(request, "contracts.create"),
    )
    if contract and editable:
        context["origin"] = Estimate.objects.using(alias).filter(contract_id=pk).first()
    if contract and request.GET.get("panel") == "bills":
        return render(request, ROOT + "panel.html", context)
    mode = request.GET.get("mode", "detail" if pk else "edit")
    if mode != "detail" and not editable:
        raise PermissionDenied
    if mode == "edit":
        if not pk:
            context.update(
                clients=Partner.objects.using(alias).only("name").order_by("name"),
                companies=MyOrgUnit.objects.using(alias).only("name").order_by("name"),
            )
        kind = request.GET.get("kind", "design")
        if contract:
            kind = "change" if current else "base"
            qs = service.change_sources(alias, owner)
        elif kind not in ("quote", "design"):
            raise Http404
        source = None
        if request.GET.get("source"):
            source = next((r for r in qs if str(r.pk) == request.GET["source"]), None)
            if not source:
                raise Http404
        elif current:
            source = current
        context.update(
            source=source,
            kind=kind,
            heading=dict(Revision.KINDS)[kind],
            sources=qs.defer("snapshot") if current else [],
        )
        # Existing manually priced designs remain editable in the legacy editor.
        # A GIS snapshot can also be explicitly selected for a contract change.
        use_gis = kind == "design" and (not source or source.snapshot.get("design"))
        if contract and request.GET.get("pricing") == "gis":
            use_gis = True
        if request.GET.get("pricing") == "manual":
            use_gis = False
        if use_gis:
            context.update(
                design_inputs=(source.snapshot["design"]["inputs"]
                               if source and source.snapshot.get("design") else design.default_inputs()),
                facilities=design.FACILITIES, point_terrain=design.PT, db_terrain=design.DB,
                rates=design.PRICES, cut_units=design.CUTS, default_cut=design.DEFAULT_CUT,
                rate_sets=rate_sets(alias) if not contract else [],

            )
            return render(request, ROOT + "design.html", context)
    elif mode == "transfer" and not contract and pk and owner.status == "won":
        if not context["can_create"]:
            raise PermissionDenied
        quotes = qs.filter(kind="quote")
        design_revision = qs.filter(kind="design").first()
        basis = design_revision if owner.sector == "public" and design_revision else quotes.first()
        context.update(
            code=next_contract_code(alias),
            quotes=quotes.defer("snapshot"),
            basis=basis,
            form=ContractForm(),
        )
    elif mode == "kickoff" and current:
        context.update(docs=service.KICKOFF)
    elif mode == "detail" and pk:
        revision = qs.first()
        if request.GET.get("version"):
            revision = next((r for r in qs if str(r.id) == request.GET["version"]), None)
            if not revision:
                raise Http404
        context.update(rev=revision)
        if revision:
            snapshot = revision.snapshot
            if request.GET.get("format") == "xlsx":
                if revision.kind != "design" or not snapshot.get("design"):
                    raise Http404
                return design_xlsx(snapshot)
            context.update(s=snapshot, tax_label=service.VAT.get(snapshot.get("vat")))
            if revision.previous_id:
                previous = qs.get(id=revision.previous_id)
                context.update(
                    previous=previous,
                    delta=revision.total - previous.total,
                    diff=service.comparison(previous.snapshot, snapshot),
                    applicable=current and current.id == previous.pk,
                )
    else:
        raise Http404
    return render(request, ROOT + mode + ".html", context)
