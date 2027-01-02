"""Company register. Asset identity and evidence share the selected orgunit."""
from uuid import UUID

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connections, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .company_models import CompanyAsset, CompanyProfile
from .models import MyOrgUnit
from .services.company_overview import EVIDENCE_PURPOSE, evidence_candidates, replace_evidence, record_evidence, validate_evidence
from .services.entity_access import authorize_scope_read, authorize_scope_write


class AssetForm(forms.ModelForm):
    class Meta:
        model = CompanyAsset
        fields = ('kind', 'name', 'identifier', 'model', 'model_year', 'ownership',
                  'specification', 'grade', 'manager', 'acquired_on', 'cost', 'status',
                  'verified_on', 'verification_until', 'inspection_until', 'insurance_until')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['kind'].disabled = not self.instance._state.adding
        for field in self.fields.values():
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})
            field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'

    def clean_identifier(self):
        return self.cleaned_data['identifier'].strip().upper()

    def clean(self):
        data = super().clean()
        if data.get('kind') == CompanyAsset.VEHICLE:
            data.update(model='', specification='', grade='', verified_on=None, verification_until=None)
            if data.get('identifier'):
                data['identifier'] = ''.join(data['identifier'].split())
        else:
            data.update(model_year=None, inspection_until=None, insurance_until=None)
            if data.get('verified_on') and data.get('verification_until') and data['verified_on'] > data['verification_until']:
                self.add_error('verification_until', '검정 만료일은 검정일보다 빠를 수 없습니다.')
        return data


def deadlines(asset, today):
    dates = [('정기검사', asset.inspection_until), ('보험', asset.insurance_until)] if (
        asset.kind == CompanyAsset.VEHICLE) else [('검정', asset.verification_until)]
    return sorted([(label, date, (date-today).days) for label, date in dates if date], key=lambda x: x[1])


def ledger(request, alias, company):
    with connections[alias].cursor() as cursor:
        cursor.execute("SELECT to_regclass('ops.company_asset')")
        if not cursor.fetchone()[0]:
            raise Http404('장비·차량대장이 활성화되지 않았습니다.')
    writing = request.method == 'POST'
    can_edit = authorize_scope_write(request, alias, 'orgunit', company.pk)
    if writing and not can_edit:
        raise PermissionDenied
    today = timezone.localdate()
    companies = MyOrgUnit.objects.using(alias).order_by('name', 'id')
    branches = CompanyProfile.objects.using(alias).filter(parent_id=company.pk, node_kind='branch')
    allowed = [company.pk] + [pk for pk in branches.values_list('company_id', flat=True)
                              if authorize_scope_read(request, alias, 'orgunit', pk)]
    assets = CompanyAsset.objects.using(alias).filter(company_id__in=allowed)
    rows = list(assets.select_related('company').order_by('-updated_at', 'id'))
    for row in rows:
        row.dates = deadlines(row, today)
        row.due = any(0 <= days <= 30 for _, _, days in row.dates)
    ctx = dict(obj=company, companies=companies, section='assets', can_edit=can_edit,
               units=companies.filter(pk__in=allowed), assets=rows, states=CompanyAsset.STATES,
               today=today, series=[])
    record_id = request.GET.get('record')
    if record_id is not None or request.GET.get('new') == '1':
        if not record_id and not can_edit:
            raise PermissionDenied
        try:
            pk = UUID(record_id) if record_id is not None else None
        except ValueError:
            raise Http404
        own = assets.filter(company_id=company.pk)
        record = get_object_or_404(own, pk=pk) if pk else CompanyAsset(company_id=company.pk)
        if not pk and request.GET.get("kind") == CompanyAsset.VEHICLE:
            record.kind = CompanyAsset.VEHICLE
        form = AssetForm(request.POST if writing else None, instance=record)
        candidates = evidence_candidates(alias, company.pk, 'asset')
        selected = set(record_evidence(alias, company.pk, 'asset', pk).values_list('attachment_id', flat=True)) if pk else set()
        if writing:
            valid = form.is_valid()
            try:
                selected = validate_evidence(alias, company.pk, 'asset', request.POST.getlist('evidence'))
            except ValidationError as error:
                form.add_error(None, error)
                valid = False
            if valid:
                try:
                    with transaction.atomic(using=alias):
                        if pk:
                            current = get_object_or_404(own.select_for_update(), pk=pk)
                            if request.POST.get('revision') != current.updated_at.isoformat():
                                raise ValidationError('다른 사용자가 수정했습니다. 닫고 다시 열어 주세요.')
                        record.save(using=alias, force_insert=not pk, force_update=bool(pk))
                        replace_evidence(alias, record, 'asset', selected)
                except ValidationError as error:
                    form.add_error(None, error)
                except IntegrityError:
                    if not own.filter(kind=record.kind, identifier=record.identifier).exclude(pk=record.pk).exists():
                        raise
                    form.add_error('identifier', '이미 등록된 제조번호 또는 차량번호입니다.')
                else:
                    messages.success(request, '장비·차량대장에 저장했습니다.')
                    return redirect(reverse('tenant:myinfo_orgunit_detail', args=[company.pk]) + '?section=assets')
        ctx.update(form=form, record_id=pk, revision=record.updated_at.isoformat() if pk else '',
                   attachments=candidates.filter(pk__in=selected), purpose=EVIDENCE_PURPOSE['asset'])
        if can_edit:
            ctx['available_attachments'] = candidates.exclude(pk__in=selected)
    elif writing:
        raise Http404
    return render(request, 'geoflow_ops/myinfo/company_overview.html', ctx)
