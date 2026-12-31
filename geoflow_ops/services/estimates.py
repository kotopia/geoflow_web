"""Price and snapshot tenant estimates. All writes run under an owner row lock."""

from datetime import date
from decimal import Decimal
import re
import json
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from ..forms import ContractForm
from ..models import Contract, Estimate, EstimateRevision as Revision, MyOrgUnit, Partner, ProcessEvent
from ..process_workflow import default_stage_for_event
from . import design_estimates
from .contract_project_pair import create_project_for_new_contract, policy_ext

VAT = {"add": "부가세 별도 10%", "in": "부가세 포함", "none": "면세"}
MAX_WON = 99_999_999_999_999
KICKOFF = {
    "letter": "착수 공문",
    "start": "착수계",
    "lead": "책임기술자 선임계",
    "rep": "대표자 보안각서",
    "team": "참여자 보안각서",
    "plan": "사업수행계획서",
    "schedule": "예정공정표",
    "org": "조직도",
    "equipment": "투입장비 현황",
}


def check(condition, message):
    if not condition:
        raise ValidationError(message)


def identifier(value):
    try:
        return UUID(str(value))
    except ValueError:
        raise ValidationError("대상을 다시 선택하세요.")


def field(value, label, limit=160, *, required=True):
    value = (value or "").strip()
    check(
        (value or not required) and len(value) <= limit and "\x00" not in value,
        f"{label} 입력을 확인하세요. (최대 {limit}자)",
    )
    return value


def effective_date(data):
    try:
        result = date.fromisoformat(data.get("day", ""))
    except ValueError:
        raise ValidationError("날짜를 확인하세요.")
    check(result <= timezone.localdate(), "미래 날짜로 확정할 수 없습니다.")
    return result


def won(value):
    check(re.fullmatch(r"-?[0-9]{1,14}", value or ""), "금액은 14자리 이내의 원 단위 정수로 입력하세요.")
    return int(value)


def calculate(data):
    columns = [data.getlist(key) for key in ("item", "unit", "qty", "price")]
    count = len(columns[0])
    check(1 <= count <= 200 and all(len(c) == count for c in columns), "내역 항목을 1~200개 입력하세요.")
    rows = []
    for item, unit, qty, price in zip(*columns):
        check(
            re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,3})?", qty) and Decimal(qty) > 0,
            "수량은 소수 셋째 자리까지 양수로 입력하세요.",
        )
        price = won(price)
        check(price >= 0, "단가는 0원 이상이어야 합니다.")
        rows.append(
            dict(
                item=field(item, "항목"),
                unit=field(unit, "단위", 20),
                qty=qty,
                price=price,
                amount=int(Decimal(qty) * price),
            )
        )
    vat = data.get("vat")
    check(vat in VAT, "부가세 적용 방식을 선택하세요.")
    sub = sum(r["amount"] for r in rows)
    tax = sub // 10 if vat == "add" else sub - (10 * sub + 5) // 11 if vat == "in" else 0
    adjustment = won(data.get("adjustment") or "0")
    total = sub + (tax if vat == "add" else 0) + adjustment
    check(0 < sub <= MAX_WON and 0 < total <= MAX_WON, "합계는 0원 초과 14자리 이내여야 합니다.")
    return dict(
        rows=rows,
        sub=sub,
        vat=vat,
        tax=tax,
        adjustment=adjustment,
        total=total,
        note=field(data.get("note"), "비고", 1500, required=False),
    )



def calculate_gis(data):
    """Only fixed server pricing is accepted; posted totals are ignored."""
    raw = data.get("design_data", "")
    check(len(raw) <= 32000, "설계 입력 크기를 확인하세요.")
    try:
        inputs = json.loads(raw)
    except (ValueError, TypeError):
        raise ValidationError("설계 입력을 확인하세요.")
    result, _ = design_estimates.build(inputs)
    result["note"] = field(data.get("note"), "비고", 1500, required=False)
    return result


def pricing(data, kind):
    if data.get("pricing") == "gis":
        check(kind in ("design", "base", "change"), "설계 산식은 설계 및 계약 내역에만 적용합니다.")
        return calculate_gis(data)
    return calculate(data)


def comparison(previous, current):
    """Aggregate like items, including deletions and duplicate labels."""
    groups = {}
    for side, snapshot in (("before", previous), ("after", current)):
        for r in snapshot["rows"]:
            key = (r["item"], r["unit"])
            row = groups.setdefault(
                key,
                dict(
                    item=key[0],
                    unit=key[1],
                    before=0,
                    after=0,
                    before_qty=Decimal(0),
                    after_qty=Decimal(0),
                ),
            )
            row[side] += r["amount"]
            row[side + "_qty"] += Decimal(r["qty"])
            row["delta"] = row["after"] - row["before"]
    return list(groups.values())


def parties(owner):
    org = owner.org_unit
    return dict(
        name=owner.name,
        client=owner.client.name if owner.client_id else "",
        company=org.name if org else "",
        representative=org.rep_name if org else "",
        address=org.address if org else "",
        business_no=org.biz_no if org else "",
    )


def record(alias, estimate, actor, text, revision=None):
    estimate.history.append(
        dict(
            at=timezone.localtime().strftime("%Y-%m-%d %H:%M"),
            actor=actor,
            text=text,
            revision=str(revision.pk) if revision else "",
        )
    )
    estimate.save(using=alias)


def revisions(alias, owner):
    qs = Revision.objects.using(alias)
    if isinstance(owner, Estimate):
        return qs.filter(estimate_id=owner.pk)
    return qs.filter(contract_id=owner.pk)


def selected(qs, value, kinds):
    revision = qs.filter(id=identifier(value), kind__in=kinds).first()
    check(revision, "선택한 문서와 버전을 확인하세요.")
    return revision


def latest(qs):
    return qs.filter(applied_at__isnull=False).order_by("-applied_at", "-created_at").first()


def save_version(alias, owner, kind, snapshot, actor, *, source=None, previous=None, day=None):
    seq = revisions(alias, owner).filter(kind=kind).count() + 1
    relation = {"estimate_id": owner.pk} if isinstance(owner, Estimate) else {"contract_id": owner.pk}
    return Revision.objects.using(alias).create(
        **relation,
        kind=kind,
        seq=seq,
        source_id=source.pk if source else None,
        previous_id=previous.pk if previous else None,
        applied_at=day,
        snapshot=snapshot,
        total=snapshot["total"],
        created_by=actor,
    )


def event(alias, contract, actor, revision, code):
    ProcessEvent.objects.using(alias).create(
        scope_type="contract",
        scope_id=contract.pk,
        contract_id=contract.pk,
        stage=default_stage_for_event(code),
        event_type=code,
        status="done",
        title="견적에서 계약 체결" if code == "contract_signed" else f"설계변경 확정 · {revision}",
        occurred_at=revision.applied_at,
        created_by=actor,
    )


def new_estimate(alias, data):
    name = data.get("name")
    if data.get("pricing") == "gis":
        inputs = calculate_gis(data)["design"]["inputs"]
        name = " ".join((inputs["project"], inputs["service"]))[:160]
    estimate = Estimate(name=field(name, "건명"), sector=data.get("sector"))
    check(estimate.sector in dict(Estimate._meta.get_field("sector").choices), "발주 구분을 선택하세요.")
    estimate.code = f"Q-{timezone.localdate():%Y}-{estimate.pk.hex[:8].upper()}"
    for model, key in ((Partner, "client"), (MyOrgUnit, "org_unit")):
        pk = identifier(data.get(key))
        check(model.objects.using(alias).filter(pk=pk).exists(), "거래처와 계약 회사를 확인하세요.")
        setattr(estimate, key + "_id", pk)
    estimate.save(using=alias, force_insert=True)
    return estimate


def transfer(alias, estimate, data, actor):
    check(estimate.status == "won", "수주한 건만 계약으로 전환할 수 있습니다.")
    qs = revisions(alias, estimate)
    source = selected(qs, data.get("source"), ("design", "quote"))
    award = selected(qs, data["award"], ("quote",)) if data.get("award") else None
    check(
        award or (estimate.sector == "public" and source.kind == "design"), "수주 견적서를 선택하세요."
    )
    day = effective_date(data)
    total = won(data.get("amount"))
    check(total > 0, "계약 금액을 확인하세요.")
    adjustment = source.snapshot["adjustment"] + total - int(source.total)
    check(abs(adjustment) <= MAX_WON, "조정액 범위를 확인하세요.")
    form = ContractForm(
        dict(
            code=data.get("code"),
            name=estimate.name,
            kind=data.get("kind"),
            client=estimate.client_id,
            org_unit=estimate.org_unit_id,
            amount=total,
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            project_mode=data.get("project_mode"),
            description=data.get("description", ""),
        )
    )
    form.fields["org_unit"].queryset = MyOrgUnit.objects.using(alias).all()
    if not form.is_valid():
        raise ValidationError([msg for values in form.errors.values() for msg in values])
    contract = form.save(commit=False)
    contract.ext = {"project_mode": form.cleaned_data["project_mode"], "bill_managed": True}
    contract.created_at = contract.updated_at = timezone.now()
    contract.save(using=alias, force_insert=True)
    create_project_for_new_contract(alias, contract)
    snapshot = dict(
        source.snapshot,
        **parties(estimate),
        total=total,
        adjustment=adjustment,
        award=str(award) if award else "",
        award_id=str(award.pk) if award else "",
        basis=str(source),
        basis_total=int(source.total),
        valid_until="",
    )
    base = save_version(alias, contract, "base", snapshot, actor, source=source, day=day)
    event(alias, contract, actor, base, "contract_signed")
    estimate.status, estimate.contract_id = "converted", contract.pk
    record(alias, estimate, actor, f"계약 전환 · {contract.code} · 기준 {source}", source)
    return contract


def stamp(alias, revision, action):
    now = timezone.now()
    if action == "issue":
        check(not revision.issued_at, "이미 발행했습니다.")
        revision.issued_at = now
    else:
        check(
            revision.issued_at and not revision.submitted_at,
            "발행 후 한 번만 제출을 기록할 수 있습니다.",
        )
        revision.submitted_at = now
    revision.save(using=alias, update_fields=["issued_at", "submitted_at"])
    return ("발행" if action == "issue" else "제출 기록") + f" · {revision}"


def update_estimate(alias, pk, data, actor):
    with transaction.atomic(using=alias):
        action = data.get("action")
        if pk:
            estimate = Estimate.objects.using(alias).select_for_update().get(pk=pk)
            check(not estimate.contract_id, "이미 전환한 견적입니다.")
        else:
            check(action == "save", "먼저 내역을 등록하세요.")
            estimate = new_estimate(alias, data)
        qs = revisions(alias, estimate)
        revision = None
        if action == "save":
            kind = data.get("kind")
            check(kind in ("design", "quote"), "문서 유형을 선택하세요.")
            source = selected(qs, data["source"], ("design", "quote")) if data.get("source") else None
            validity = data.get("valid_until") if kind == "quote" else None
            if validity:
                try:
                    validity = date.fromisoformat(validity).isoformat()
                except ValueError:
                    raise ValidationError("견적 유효기한을 확인하세요.")
            snapshot = dict(
                pricing(data, kind),
                **parties(estimate),
                basis=str(source) if source else "",
                valid_until=validity or "",
            )
            revision = save_version(alias, estimate, kind, snapshot, actor, source=source)
            text = f"{revision} 작성"
        elif action in ("issue", "submit"):
            revision = selected(qs, data.get("revision"), ("quote", "design"))
            text = stamp(alias, revision, action)
            if action == "submit" and estimate.status in ("draft", "hold"):
                estimate.status = "submitted"
        elif action == "state":
            status = data.get("status")
            check(status in ("draft", "negotiating", "won", "lost", "hold"), "상태를 확인하세요.")
            check(
                status != "won" or estimate.sector == "public" or qs.filter(kind="quote").exists(),
                "민간 수주에는 견적서가 필요합니다.",
            )
            estimate.status = status
            text = "상태 변경 · " + estimate.get_status_display()
        elif action == "transfer":
            return transfer(alias, estimate, data, actor), None
        else:
            raise ValidationError("요청을 확인하세요.")
        record(alias, estimate, actor, text, revision)
        return estimate, revision


def change_sources(alias, contract):
    estimate = Estimate.objects.using(alias).filter(contract_id=contract.pk).first()
    documents = revisions(alias, contract).filter(applied_at__isnull=False)
    if estimate:
        documents = documents | revisions(alias, estimate).filter(kind="design")
    return documents.order_by("-created_at")


def mark_managed(alias, contract, total):
    contract.ext = dict(policy_ext(contract), bill_managed=True)
    contract.amount = total
    contract.updated_at = timezone.now()
    contract.save(using=alias, update_fields=["amount", "ext", "updated_at"])


def update_contract(alias, pk, data, actor):
    with transaction.atomic(using=alias):
        contract = Contract.objects.using(alias).select_for_update().get(pk=pk)
        qs = revisions(alias, contract)
        current = latest(qs)
        action = data.get("action")
        if action in ("issue", "submit"):
            revision = selected(qs, data.get("revision"), ("base", "change", "kickoff"))
            check(
                revision.applied_at or revision.kind == "kickoff", "변경안은 확정 후 발행할 수 있습니다."
            )
            stamp(alias, revision, action)
            return contract, revision
        if action == "base":
            check(not current, "이미 최초 내역이 있습니다.")
            snapshot = dict(pricing(data, "base"), **parties(contract))
            check(snapshot["total"] == contract.amount, "최초 내역 합계를 현재 계약금액과 맞춰 주세요.")
            revision = save_version(alias, contract, "base", snapshot, actor, day=effective_date(data))
            mark_managed(alias, contract, contract.amount)
            return contract, revision
        check(current and current.total == contract.amount, "현재 계약금액과 확정 내역을 확인하세요.")
        check(
            str(current.pk) == data.get("previous"),
            "현재 확정 내역이 변경되었습니다. 새로고침 후 다시 작성하세요.",
        )
        if action == "change":
            source = selected(
                change_sources(alias, contract), data.get("source"), ("design", "base", "change")
            )
            snapshot = dict(pricing(data, "change"), **parties(contract), basis=str(source))
            check(snapshot["note"], "변경 사유를 입력하세요.")
            revision = save_version(
                alias, contract, "change", snapshot, actor, previous=current, source=source
            )
        elif action == "apply":
            revision = selected(qs, data.get("revision"), ("change",))
            check(
                not revision.applied_at and revision.previous_id == current.pk,
                "이전 차수를 기준으로 한 변경안입니다. 최신 확정본으로 다시 작성하세요.",
            )
            revision.applied_at = effective_date(data)
            check(revision.applied_at >= current.applied_at, "직전 확정일 이후 날짜를 선택하세요.")
            revision.save(using=alias, update_fields=["applied_at"])
            mark_managed(alias, contract, revision.total)
            event(alias, contract, actor, revision, "contract_change")
        elif action == "kickoff":
            docs = [
                dict(title=title, body=field(data.get(key), title, 4000))
                for key, title in KICKOFF.items()
                if key in data.getlist("docs")
            ]
            check(docs, "착수 서류를 하나 이상 선택하세요.")
            snapshot = dict(
                **parties(contract),
                total=int(contract.amount),
                docs=docs,
                basis=str(current),
                start=str(contract.start_date or ""),
                end=str(contract.end_date or ""),
                code=contract.code,
                day=effective_date(data).isoformat(),
            )
            revision = save_version(alias, contract, "kickoff", snapshot, actor, source=current)
        else:
            raise ValidationError("요청을 확인하세요.")
        return contract, revision
