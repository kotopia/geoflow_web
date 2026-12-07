"""Consolidate standard codes without reusing a code for unrelated income."""
from django.db import migrations


SQL = """
CREATE TEMP TABLE gf_groups(code text PRIMARY KEY, label text, pos serial) ON COMMIT DROP;
INSERT INTO gf_groups(code,label) VALUES
('business','사업소득'),('extra','기타소득'),('staff','인건비'),('vendors','외주비'),
('site','현장경비'),('tools','장비·차량비'),('office','사무·운영비'),('bid','입찰·계약비'),
('finance','세금·금융비용'),('assets','자산취득'),('transfer','자금이동'),('loans','차입금'),('other','기타');

CREATE TEMP TABLE gf_root ON COMMIT DROP AS
SELECT id FROM ops.settings_nodes WHERE field_ref='finance.transaction_category';
DO $$ BEGIN
 IF (SELECT count(*) FROM gf_root) <> 1 THEN RAISE EXCEPTION 'Invalid finance category root'; END IF;
END $$;
INSERT INTO ops.settings_nodes(parent_id,code,name,node_type,ord,locked)
SELECT id,'ledger_group_'||code,label,'group',pos*10,true FROM gf_root CROSS JOIN gf_groups;

CREATE TEMP TABLE gf_labels(code text PRIMARY KEY, old_name text, label text, grp text, hints text) ON COMMIT DROP;
INSERT INTO gf_labels VALUES
('contract_payment','계약대금','용역수입','사업소득','선급금 기성금 준공금 단건 측량 일반용역'),
('property_income',NULL,'부동산수입','사업소득','부동산 임대료 월세 수입 (보증금 제외)'),
('other_income','기타수입','기타수입','기타소득','예금이자 지원금 보조금 장비임대수입 기타 영업 외 수입'),
('outsourcing','외주비','외주비','외주비','기준점 측량 탐사 GPR EML GIS DB CAD 기술검토 자문 위탁'),
('travel','교통·숙박비','교통비','현장경비','출장 여비 기차 버스 택시 (숙박비 별도)'),
('materials','현장재료비','현장재료비','현장경비','측량못 페인트 말뚝 표지판 수치지도 항공사진'),
('equipment','장비비','장비비','장비·차량비','측량기기 임차 수리 검교정 성능검사 배터리 케이블'),
('rent','임차료','임차료','사무·운영비','사무실 현장사무실 임시창고 월세'),
('maintenance','관리비','관리비','사무·운영비','건물 관리비 전기 수도 가스 수도광열비'),
('telecom','통신비','통신·전산비','사무·운영비','전화 인터넷 휴대폰 AWS 클라우드 서버 도메인 호스팅'),
('relations','업무추진비','업무추진비','사무·운영비','거래처 식사 선물 광고 홍보물'),
('bid','입찰관련비','입찰관련비','입찰·계약비','입찰정보 제안서 제작 기업 등록 인증 갱신'),
('bank_fee','금융수수료','금융수수료','세금·금융비용','이체 중도상환 수수료 대출보증료'),
('insurance','기타보험료','보험료','세금·금융비용','업무용 화재보험 배상책임보험 대표자 임원보험 중 회사 부담 비용 (적립분 별도)'),
('saving_policy','보험자산·적립금','금융자산','자산취득','주식 취득 매각 저축성보험 적립분 회수'),
('equipment_buy','측량·탐사장비 구입','장비 구입','자산취득','GNSS 탐사기 측량기기 신규 취득'),
('deposit_paid','보증금 지급','보증금','자금이동','임대차 보증금 지급 및 반환'),
('loan_in','대출실행','대출금','차입금','입금은 대출 실행, 출금은 원금 상환 (이자 별도)');

INSERT INTO ops.settings_nodes(parent_id,code,name,node_type,ord)
SELECT r.id,l.code,l.label,'value',15 FROM gf_root r CROSS JOIN gf_labels l WHERE l.old_name IS NULL;
INSERT INTO fin.category_reporting(category_id,treatment)
SELECT v.id,'income' FROM ops.settings_nodes v JOIN gf_root r ON r.id=v.parent_id WHERE v.code='property_income';
UPDATE ops.settings_nodes v SET name=l.label,updated_at=now()
FROM gf_labels l,gf_root r WHERE v.parent_id=r.id AND v.code=l.code AND v.name=l.old_name;
INSERT INTO fin.category_detail(category_id,group_name,keywords)
SELECT v.id,l.grp,l.hints FROM ops.settings_nodes v JOIN gf_root r ON r.id=v.parent_id JOIN gf_labels l ON l.code=v.code
ON CONFLICT(category_id) DO UPDATE SET group_name=excluded.group_name,keywords=excluded.keywords;

CREATE TEMP TABLE gf_map(src text PRIMARY KEY,dst text) ON COMMIT DROP;
INSERT INTO gf_map VALUES
('service_income','contract_payment'),('rental_income','other_income'),('interest_income','other_income'),
('grant','other_income'),('survey_work','outsourcing'),('detection','outsourcing'),('gis_work','outsourcing'),
('consulting','outsourcing'),('field_rent','rent'),('data_fee','materials'),('equipment_rent','equipment'),
('repair','equipment'),('calibration','equipment'),('parts','equipment'),('utilities','maintenance'),
('cloud','telecom'),('promotion','relations'),('certification','bid'),('liability','insurance'),
('credit_fee','bank_fee'),('deposit_return','deposit_paid'),('loan_out','loan_in');
-- Never change historical reporting where the tenant chose different treatments.
CREATE TEMP TABLE gf_move ON COMMIT DROP AS
SELECT m.*,a.id AS old_id,b.id AS new_id FROM gf_map m CROSS JOIN gf_root root
JOIN ops.settings_nodes a ON a.parent_id=root.id
JOIN ops.settings_nodes b ON b.parent_id=root.id
LEFT JOIN fin.category_reporting ar ON ar.category_id=a.id
LEFT JOIN fin.category_reporting br ON br.category_id=b.id
WHERE a.code=m.src AND b.code=m.dst AND ar.treatment IS NOT DISTINCT FROM br.treatment AND b.active;
UPDATE fin.transactions t SET category_code=m.dst,updated_at=now() FROM gf_move m WHERE t.category_code=m.src;
UPDATE fin.payment_requests t SET category_code=m.dst,updated_at=now() FROM gf_move m WHERE t.category_code=m.src;
UPDATE fin.transaction_parts p SET category_id=m.new_id FROM gf_move m WHERE p.category_id=m.old_id;
UPDATE fin.ledger_rules p SET category_id=m.new_id FROM gf_move m WHERE p.category_id=m.old_id;
WITH sums AS (
 SELECT b.contract_id,coalesce(m.new_id::text,e.key) AS k,sum(e.value::numeric) AS amount
 FROM fin.contract_budgets b CROSS JOIN LATERAL jsonb_each_text(b.amounts) e
 LEFT JOIN gf_move m ON m.old_id::text=e.key
 GROUP BY b.contract_id,coalesce(m.new_id::text,e.key)
), combined AS (
 SELECT contract_id,jsonb_object_agg(k,amount) AS amounts FROM sums GROUP BY contract_id
)
UPDATE fin.contract_budgets b SET amounts=c.amounts,revision=b.revision+1 FROM combined c
WHERE b.contract_id=c.contract_id AND b.amounts IS DISTINCT FROM c.amounts;
UPDATE ops.settings_nodes v SET active=false,updated_at=now() FROM gf_root r
WHERE v.parent_id=r.id AND (v.id IN (SELECT old_id FROM gf_move) OR v.code='executive_policy');
-- Preserve tenant-specific entries and any retained history in an existing group.
INSERT INTO fin.category_detail(category_id,group_name,keywords)
SELECT v.id,'기타','' FROM ops.settings_nodes v JOIN gf_root r ON r.id=v.parent_id WHERE v.node_type='value'
ON CONFLICT DO NOTHING;
UPDATE fin.category_detail d SET group_name='기타' FROM ops.settings_nodes v,gf_root r
WHERE v.id=d.category_id AND v.parent_id=r.id AND d.group_name NOT IN (SELECT label FROM gf_groups);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0066_contract_budgets")]
    operations = [migrations.RunSQL(SQL)]
