"""Company/branch inventory. Only the assigned unit owns a record and its evidence."""

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from ..company_models import CompanyAsset, CompanyProfile, CompanyEvidence
from .company_overview import EVIDENCE_PURPOSE, validate_evidence, replace_evidence
from .entity_access import authorize_scope_read, authorize_scope_write


class AssetForm(forms.ModelForm):
    unit = forms.UUIDField(label='소속')
    record = forms.UUIDField(required=False, widget=forms.HiddenInput)
    version = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = CompanyAsset
        fields = ['kind', 'name', 'number', 'model', 'ownership', 'specification', 'grade',
                  'unit', 'manager', 'acquired_on', 'cost', 'status', 'inspected_on',
                  'expires_on', 'insured_until']

    def __init__(self, units, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['unit'].widget = forms.Select(choices=list(units.items()))
        for field in self.fields.values():
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})
            field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'

    def clean(self):
        data = super().clean()
        if data.get('kind') == 'vehicle':
            data.update(inspected_on=None, specification='', grade='')
            year = data.get('model')
            if year and not (year.isascii() and year.isdigit() and len(year) == 4):
                self.add_error('model', '연식은 네 자리로 입력하세요.')
        else:
            data['insured_until'] = None
            start, end = data.get('inspected_on'), data.get('expires_on')
            if start and end and start > end:
                self.add_error('expires_on', '검정 만료일은 검정일보다 빠를 수 없습니다.')
        return data


def units_for(request, alias, obj, *, lock=False):
    profiles = CompanyProfile.objects.using(alias)
    if lock:
        profiles = profiles.select_for_update()
    units = {obj.pk: obj.name}
    if profiles.filter(company_id=obj.pk, node_kind='branch').exists():
        return units
    for branch in profiles.filter(parent_id=obj.pk, node_kind='branch').select_related('company'):
        if authorize_scope_read(request, alias, 'orgunit', branch.company_id):
            units[branch.company_id] = branch.company.name
    return units


def deadlines(asset, today):
    result = []
    for label, day in [('검사' if asset.kind == 'vehicle' else '검정', asset.expires_on),
                       ('보험', asset.insured_until)]:
        if day:
            delta = (day - today).days
            result.append(dict(label=label, date=day, days=delta, due=0 <= delta <= 30))
    return sorted(result, key=lambda item: item['date'])


def inventory(request, alias, obj, today, can_edit):
    units = units_for(request, alias, obj)
    writable = {key for key in units if can_edit and authorize_scope_write(request, alias, 'orgunit', key)}
    rows = []
    links = CompanyEvidence.objects.using(alias).filter(
        company_id__in=units, record_kind='asset', attachment__active=True,
        attachment__is_deleted=False, attachment__deleted_at__isnull=True,
        attachment__entity_type='orgunit', attachment__purpose=EVIDENCE_PURPOSE['asset']
    ).select_related('attachment')
    evidence = {}
    for link in links:
        if link.attachment.entity_id == link.company_id:
            evidence.setdefault((link.company_id, link.record_id), []).append(
                dict(id=link.attachment_id, name=link.attachment.original_name))
    for item in CompanyAsset.objects.using(alias).filter(company_id__in=units).order_by('name', 'id'):
        dates = deadlines(item, today)
        rows.append(dict(forms.model_to_dict(item, exclude=['company', 'id']),
                         unit=item.company_id, record=item.pk, version=item.updated_at.isoformat(),
                         editable=item.company_id in writable, dates=dates,
                         due=any(d['due'] for d in dates), state=item.get_status_display(),
                         label=item.get_kind_display(), company_name=units[item.company_id],
                         evidence=evidence.get((item.company_id, item.pk), [])))
    return dict(asset_rows=rows, asset_form=AssetForm(units), asset_units=units,
                asset_states=CompanyAsset.STATES, writable_units=list(writable),
                asset_purpose=EVIDENCE_PURPOSE['asset'])


@require_POST
def save_asset(request, alias, obj):
    try:
        with transaction.atomic(using=alias):
            units = units_for(request, alias, obj, lock=True)
            form = AssetForm(units, request.POST)
            if not form.is_valid():
                return JsonResponse({'error': ' '.join(
                    f'{form[key].label} · {errors[0]}' for key, errors in form.errors.items())}, status=400)
            data = form.cleaned_data
            unit = data['unit']
            if unit not in units or not authorize_scope_write(request, alias, 'orgunit', unit):
                raise PermissionDenied
            asset = form.save(commit=False)
            if data['record']:
                old = get_object_or_404(CompanyAsset.objects.using(alias).select_for_update(),
                                        pk=data['record'], company_id__in=units)
                if not authorize_scope_write(request, alias, 'orgunit', old.company_id):
                    raise PermissionDenied
                if old.kind != asset.kind or old.updated_at.isoformat() != data['version']:
                    return JsonResponse({'error': '자료가 변경되었습니다. 새로고침 후 다시 확인하세요.'}, status=409)
                if old.company_id != unit and CompanyEvidence.objects.using(alias).filter(
                        record_kind='asset', record_id=old.pk).exists():
                    raise ValidationError('증빙이 연결된 자산은 소속 변경 전에 증빙 연결을 해제하세요.')
                asset.pk = old.pk
            asset.company_id = unit
            ids = validate_evidence(alias, unit, 'asset', request.POST.getlist('evidence'))
            asset.save(using=alias, force_update=bool(data['record']), force_insert=not data['record'])
            replace_evidence(alias, asset, 'asset', ids)
    except ValidationError as exc:
        return JsonResponse({'error': exc.messages[0]}, status=400)
    except IntegrityError as exc:
        if getattr(getattr(exc.__cause__, 'diag', None), 'constraint_name', '') != 'company_asset_number':
            raise
        return JsonResponse({'error': '같은 소속에 이미 등록된 번호입니다.'}, status=409)
    return JsonResponse({'id': asset.pk})
