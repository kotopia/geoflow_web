"""Tenant-owned transaction categories and cash-basis annual reporting."""
from django.db import connections
from django.utils import timezone


CATEGORY_HELP = {
    "contract_payment": "계약한 용역의 대금입니다. 선급금, 기성금, 준공금이 해당합니다.",
    "outsourcing": "외부 업체나 전문가에게 맡긴 작업의 대가입니다. 측량·탐사 위탁, CAD 편집, GIS DB 구축 등이 해당합니다.",
    "labor": "임직원 급여입니다. 현장 보조인력의 일당은 일용인건비로 구분합니다.",
    "equipment": "측량·탐사 장비의 임차, 수리, 성능검사에 든 비용입니다. 장비 구입은 자산 취득 여부를 먼저 확인하세요.",
    "vehicle": "차량 운행과 유지에 드는 주유비, 정비비, 통행료, 주차비 등입니다.",
    "travel": "출장 중 기차, 버스, 택시 등 이동 비용입니다. 숙박비는 별도로 구분합니다.",
    "supplies": "사용하면서 소진되는 물품 구입비입니다. 측량못, 표시용 페인트, 복사용지, 토너 등이 해당합니다.",
    "tax": "자동차세, 재산세 등 회사가 부담하는 세금과 공과금입니다.",
    "other": "다른 분류에 해당하지 않는 거래입니다. 적요에 용도를 남기고 집계 기준을 확인하세요.",
    "rent": "사무실, 현장사무소, 창고 등의 사용료입니다. 월세와 임차보증금을 구분하세요.",
    "telecom": "전화, 인터넷, 데이터와 서버, 클라우드, 도메인 이용료입니다.",
    "bank_fee": "은행 이체 수수료 등 금융 서비스 이용에 든 수수료입니다.",
    "interest_income": "은행이 예금이나 적금에 대해 지급한 이자입니다.",
    "internal_transfer": "같은 회사 소유 계좌 사이의 자금 이동입니다. 주거래 계좌에서 경비 계좌로 이체한 경우가 해당합니다.",
    "deposit_return": "기존에 지급한 보증금을 돌려받은 거래입니다. 사무실 임대차 종료에 따른 보증금 반환 등이 해당합니다.",
}


def category_rules(alias):
    with connections[alias].cursor() as cur:
        cur.execute("""
            SELECT v.id::text, v.code, v.name, v.active, COALESCE(r.treatment,''), v.description, COALESCE(d.group_name,'기타'), COALESCE(d.keywords,'')
              FROM ops.settings_nodes c JOIN ops.settings_nodes v ON v.parent_id=c.id
              LEFT JOIN fin.category_detail d ON d.category_id=v.id
              LEFT JOIN fin.category_reporting r ON r.category_id=v.id
              LEFT JOIN ops.settings_nodes g ON g.parent_id=c.id AND g.node_type='group' AND g.name=d.group_name
             WHERE c.field_ref='finance.transaction_category' AND v.node_type='value'
             ORDER BY g.ord,d.group_name,v.ord,v.name
        """)
        rules = []
        for uid, code, name, active, treatment, description, group, keywords in cur.fetchall():
            detail = (description or "").strip() or CATEGORY_HELP.get(code) or (f"사용 예시 · {keywords}" if keywords else "")
            rules.append(dict(id=uid, code=code, name=name, active=active, treatment=treatment, detail=detail, group=group, keywords=keywords))
        return rules


def annual_ledger(rows, rules, year, attribution, incoming, outgoing):
    current = timezone.localdate().year
    year = int(year) if year and year.isascii() and year.isdigit() and len(year) == 4 else current
    years = sorted({current, year, *(r["date"].year for r in rows if r["date"])}, reverse=True)
    treatments = {r["code"]: r["treatment"] for r in rules}
    totals = dict(deposit=0, withdrawal=0, income=0, expense=0, excluded=0, unclassified=0, unmapped=0)
    selected = []
    for row in rows:
        scope = row["contract_id"] or ("office" if row["office_common"] else "unassigned")
        if not row["date"] or row["date"].year != year or (attribution and attribution != scope):
            continue
        amount = row["amount"]
        row["deposit"] = amount if row["type"] == incoming else None
        row["withdrawal"] = amount if row["type"] == outgoing else None
        selected.append(row)
        totals["deposit"] += row["deposit"] or 0
        totals["withdrawal"] += row["withdrawal"] or 0
        treatment = treatments.get(row["category"])
        if not row["category"]:
            totals["unclassified"] += 1
        elif not treatment or row["type"] not in (incoming, outgoing):
            totals["unmapped"] += 1
        elif treatment == "exclude":
            totals["excluded"] += 1
        else:
            net = amount if row["type"] == incoming else -amount
            totals[treatment] += net if treatment == "income" else -net
    return selected, {"year": year, "years": years, "attribution": attribution, "totals": totals}
