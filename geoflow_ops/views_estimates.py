"""Private, tenant-scoped pre-contract estimates."""

import json
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connections, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET

from control.gf_authz.permissions import gf_has_perm
from .models import MyOrgUnit
from .services.entity_access import authorize_scope_read, require_tenant_context
from .services.estimate import (
    DB_TERRAIN,
    FACILITIES,
    ITEMS,
    LINES,
    POINT_TERRAIN,
    PRICES,
    calculate,
)
from .views_saved_filters import preference_scope

TEMPLATE = "geoflow_ops/estimates/"


def number(label, initial=0, *, minimum=0, maximum=1000000, digits=3):
    return forms.DecimalField(
        label=label,
        initial=initial,
        min_value=Decimal(str(minimum)),
        max_value=maximum,
        max_digits=12,
        decimal_places=digits,
        required=False,
    )


class EstimateForm(forms.Form):
    revision = forms.IntegerField(min_value=0, initial=0, widget=forms.HiddenInput)
    title = forms.CharField(label="용역명", max_length=200)
    recipient = forms.CharField(label="수신처", max_length=120, required=False)
    date = forms.DateField(
        label="견적일",
        initial=timezone.localdate,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    mode = forms.ChoiceField(
        label="작성 방식",
        choices=[("design", "설계내역서 + 견적서"), ("direct", "견적서만 작성")],
    )
    facility = forms.ChoiceField(
        label="시설물", choices=[(k, v[0]) for k, v in FACILITIES.items()]
    )
    note = forms.CharField(
        label="특이사항",
        initial="본 견적서는 1개월간 유효합니다.",
        required=False,
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    spacing = number("기준점 간격 (m)", 500, minimum=1)
    area = number("도면 면적 (㎢)", 1)
    overhead = number("제경비 (%)", 110, maximum=1000)
    fee = number("기술료 (%)", 20, maximum=1000)
    year = forms.IntegerField(
        label="단가 적용연도",
        initial=2026,
        min_value=1900,
        max_value=2200,
        required=False,
    )
    register = forms.BooleanField(
        label="저장할 때 이 단가표를 새로 등록", required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        for k, label in LINES.items():
            f[k] = number(label + " (km)")
        for prefix, labels in (("pt", POINT_TERRAIN), ("db", DB_TERRAIN)):
            for i, label in enumerate(labels):
                f[f"{prefix}{i}"] = number(label, 100 if i == 1 else 0, maximum=100)
        for k, (label, price) in PRICES.items():
            f[k] = forms.IntegerField(
                label=label,
                initial=price,
                min_value=0,
                max_value=10**10,
                required=False,
            )
        for k, (label, unit) in ITEMS.items():
            f["qty_" + k] = number(label, digits=0 if k in ("review", "points") else 3)
            f["price_" + k] = forms.IntegerField(
                label=label, min_value=0, max_value=10**11, required=False
            )
            f["price_" + k].widget.attrs["aria-label"] = label + " 제출 단가"
            f["qty_" + k].widget.attrs["aria-label"] = label + " 수량"
        for field in f.values():
            if not isinstance(field.widget, (forms.HiddenInput, forms.CheckboxInput)):
                field.widget.attrs["class"] = (
                    "form-select"
                    if isinstance(field.widget, forms.Select)
                    else "form-control"
                )
        self.lines = [self[k] for k in LINES]
        self.terrain = [
            (label, [self[f"{prefix}{i}"] for i in range(len(labels))])
            for prefix, label, labels in (
                ("pt", "기준점", POINT_TERRAIN),
                ("db", "시설물도", DB_TERRAIN),
            )
        ]
        self.rates = [self[k] for k in PRICES]
        self.pricing = [
            (
                k,
                label,
                "식" if k == "map" else unit,
                self["qty_" + k],
                self["price_" + k],
            )
            for k, (label, unit) in ITEMS.items()
        ]

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        if data["mode"] == "direct":
            for key in ITEMS:
                data["qty_" + key] = data["qty_" + key] or 0
            if not any(data["qty_" + k] for k in ITEMS):
                raise forms.ValidationError("견적 수량을 한 항목 이상 입력하세요.")
            data["register"] = False
            return data
        for key in ("spacing", "area", "overhead", "fee", "year", *PRICES):
            if data[key] is None:
                self.add_error(key, "값을 입력하세요.")
        for key in LINES:
            data[key] = data[key] or 0
        if not sum(data[k] for k in LINES):
            raise forms.ValidationError("관로 작업량을 입력하세요.")
        for prefix, labels in (("pt", POINT_TERRAIN), ("db", DB_TERRAIN)):
            keys = [f"{prefix}{i}" for i in range(len(labels))]
            if sum(data[k] or 0 for k in keys) != 100:
                raise forms.ValidationError(
                    "기준점과 시설물도 지형 비율은 각각 합계가 100%여야 합니다."
                )
            for k in keys:
                data[k] = data[k] or 0
        return data


def scope(request):
    alias = require_tenant_context(request)
    if not (
        gf_has_perm(request, "contracts.create")
        and gf_has_perm(request, "directory.view")
    ):
        raise PermissionDenied
    # Shared contract identity check verifies contracts.view and active central group-to-DB mapping.
    _, user, group = preference_scope(request)
    return alias, group, user


def org_scope(request, org_id):
    alias, group, user = scope(request)
    if not authorize_scope_read(request, alias, "orgunit", org_id):
        raise PermissionDenied
    org = get_object_or_404(MyOrgUnit.objects.using(alias), pk=org_id)
    return alias, [group, user, org_id], org


def decode(value):
    return json.loads(value) if isinstance(value, str) else value


def encode(value):
    return json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False)


@login_required
@never_cache
@require_GET
def listing(request):
    alias, group, user = scope(request)
    orgs = list(MyOrgUnit.objects.using(alias).order_by("name", "id"))
    selected = request.GET.get("org")
    org = (
        next((o for o in orgs if str(o.pk) == selected), None)
        if selected
        else next(iter(orgs), None)
    )
    if selected and org is None:
        raise Http404
    rows = []
    if org:
        if not authorize_scope_read(request, alias, "orgunit", org.pk):
            raise PermissionDenied
        with connections[alias].cursor() as cur:
            cur.execute(
                """SELECT id, inputs->>'title', inputs->>'recipient', inputs->>'date',
                        result->'design'->>'amount', result->>'amount',updated_at
                        FROM ctr.estimates WHERE group_id=%s AND author_id=%s AND org_id=%s
                        ORDER BY updated_at DESC,id""",
                [group, user, org.pk],
            )
            rows = cur.fetchall()
    return render(
        request,
        TEMPLATE + "list.html",
        dict(
            orgs=orgs,
            org=org,
            page=Paginator(rows, 25).get_page(request.GET.get("page")),
        ),
    )


def load_estimate(alias, owner, pk):
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT inputs,result,revision FROM ctr.estimates
                       WHERE group_id=%s AND author_id=%s AND org_id=%s AND id=%s""",
            [*owner, pk],
        )
        row = cur.fetchone()
    if not row:
        raise Http404
    return decode(row[0]), decode(row[1]), row[2]


def save(alias, owner, pk, data, result, rates):
    payload = {k: v for k, v in data.items() if k not in ("register", "revision")}
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        if pk:
            cur.execute(
                """UPDATE ctr.estimates SET inputs=%s::jsonb,result=%s::jsonb,
                        revision=revision+1,updated_at=now()
                        WHERE group_id=%s AND author_id=%s AND org_id=%s AND id=%s AND revision=%s""",
                [encode(payload), encode(result), *owner, pk, data["revision"]],
            )
            if cur.rowcount != 1:
                return None
        else:
            pk = uuid4()
            cur.execute(
                """INSERT INTO ctr.estimates(group_id,author_id,org_id,id,inputs,result)
                        VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb)""",
                [*owner, pk, encode(payload), encode(result)],
            )
        if data["register"]:
            cur.execute(
                """INSERT INTO ctr.estimate_rates(group_id,author_id,org_id,id,rate_year,prices)
                        VALUES (%s,%s,%s,%s,%s,%s::jsonb)""",
                [*owner, uuid4(), data["year"], encode(rates)],
            )
    return pk


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def editor(request, org_id, pk=None):
    alias, owner, org = org_scope(request, org_id)
    initial, result, revision = load_estimate(alias, owner, pk) if pk else ({}, None, 0)
    initial["revision"] = revision
    form = EstimateForm(
        request.POST if request.method == "POST" else None, initial=initial
    )
    status = 200
    if request.method == "POST":
        result = None
        preview = request.POST.get("action") == "preview"
        if not preview and request.POST.get("action") != "save":
            return JsonResponse({"error": "작업을 선택하세요."}, status=400)
        if preview:
            form.fields["title"].required = False
        if form.is_valid():
            data = form.cleaned_data
            rates = {k: data[k] for k in PRICES}
            result = calculate(data, rates)
            if preview:
                html = render_to_string(
                    TEMPLATE + "_result.html", {"result": result}, request=request
                )
                return JsonResponse({"html": html, "items": result["quote"]})
            if pk and not gf_has_perm(request, "contracts.edit"):
                raise PermissionDenied
            # Reprints use the supplier as it appeared at the time of saving.
            result["supplier"] = {
                k: getattr(org, k)
                for k in ("name", "rep_name", "biz_no", "address", "phone")
            }
            saved = save(alias, owner, pk, data, result, rates)
            if saved:
                return redirect("tenant:estimate_edit", org_id=org_id, pk=saved)
            form.add_error(
                None,
                "다른 창에서 변경됐어요. 입력 내용을 복사한 뒤 최신 견적을 다시 열어 주세요.",
            )
            status = 409
        elif preview:
            errors = [
                f"{form.fields[k].label if k in form.fields else ''} {msg}"
                for k, v in form.errors.items()
                for msg in v
            ]
            return JsonResponse({"error": " · ".join(errors)}, status=400)
    with connections[alias].cursor() as cur:
        cur.execute(
            """SELECT rate_year,prices,created_at FROM ctr.estimate_rates
                    WHERE group_id=%s AND author_id=%s AND org_id=%s ORDER BY rate_year DESC,created_at DESC""",
            owner,
        )
        books = [
            dict(year=y, prices=decode(p), created=t) for y, p, t in cur.fetchall()
        ]
    books.append(dict(year=2026, prices={k: v for k, (_, v) in PRICES.items()}))
    return render(
        request,
        TEMPLATE + "editor.html",
        dict(
            org=org,
            form=form,
            pk=pk,
            books=books,
            result=result,
            can_save=not pk or gf_has_perm(request, "contracts.edit"),
        ),
        status=status,
    )


@login_required
@never_cache
@require_GET
def document(request, org_id, pk, kind):
    alias, owner, org = org_scope(request, org_id)
    inputs, result, _ = load_estimate(alias, owner, pk)
    if not (
        (kind == "design" and result["design"])
        or (kind == "quote" and result["complete"])
    ):
        raise Http404
    return render(
        request,
        TEMPLATE + "document.html",
        dict(org=result["supplier"], inputs=inputs, result=result, kind=kind),
    )
