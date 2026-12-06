from django.db import migrations


SQL = """
CREATE TABLE fin.category_detail (
    category_id uuid PRIMARY KEY REFERENCES ops.settings_nodes(id) ON DELETE CASCADE,
    group_name text NOT NULL, keywords text NOT NULL
);
CREATE TABLE fin.ledger_rules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    direction text NOT NULL, pattern text NOT NULL CHECK (length(pattern) BETWEEN 1 AND 500),
    category_id uuid NOT NULL REFERENCES ops.settings_nodes(id),
    contract_id uuid REFERENCES ctr.contracts(id), office boolean NOT NULL,
    partner_id uuid REFERENCES ctr.partners(id), enabled boolean NOT NULL DEFAULT true,
    CHECK (NOT office OR contract_id IS NULL), UNIQUE(org_id, direction, pattern)
);
CREATE TABLE fin.transaction_parts (
    transaction_id uuid REFERENCES fin.transactions(id) ON DELETE CASCADE,
    line integer NOT NULL, amount numeric(18,0) NOT NULL CHECK(amount>0),
    category_id uuid NOT NULL REFERENCES ops.settings_nodes(id),
    contract_id uuid REFERENCES ctr.contracts(id), office boolean NOT NULL,
    CHECK (NOT office OR contract_id IS NULL), PRIMARY KEY (transaction_id,line)
);
CREATE TEMP TABLE ledger_catalog (
    code text, label text, group_name text, keywords text, treatment text, seq serial
) ON COMMIT DROP;
INSERT INTO ledger_catalog(code,label,group_name,keywords,treatment) VALUES
('contract_payment','계약대금','용역수입','선급금 기성금 준공금','income'),
('service_income','일반용역수입','용역수입','소규모 측량 단건 용역','income'),
('rental_income','장비임대수입','기타수입','장비를 빌려주고 받은 대여료','income'),
('interest_income','예금이자','기타수입','통장 결산 이자','income'),
('grant','지원금·보조금','기타수입','고용지원 사업지원금','income'),
('other_income','기타수입','기타수입','기타 영업 외 수입','income'),
('labor','인건비','인건비','임직원 급여 월급','expense'),
('bonus','상여금','인건비','성과급 명절 보너스','expense'),
('daily_labor','일용인건비','인건비','현장 보조인력 일당','expense'),
('retirement','퇴직급여','인건비','퇴직금 퇴직연금 부담금','expense'),
('social','4대보험료','인건비','건강보험 국민연금 고용보험 산재보험 회사 부담분','expense'),
('welfare','복리후생비','인건비','직원 식대 회식 경조사','expense'),
('outsourcing','외주비','외주비','기타 외부 위탁','expense'),
('survey_work','측량외주비','외주비','기준점 현황 수준측량 위탁','expense'),
('detection','탐사외주비','외주비','지하시설물 GPR EML 위탁','expense'),
('gis_work','전산외주비','외주비','GIS DB 구축 CAD 편집 위탁','expense'),
('consulting','기술용역비','외주비','설계 기술검토 전문가 자문','expense'),
('travel','교통·숙박비','현장경비','출장 여비 교통비','expense'),
('hotel','숙박비','현장경비','호텔 모텔 현장 숙소','expense'),
('field_meal','현장식비','현장경비','작업자 식사 도시락','expense'),
('field_rent','현장임차료','현장경비','현장사무실 임시창고 월세','expense'),
('materials','현장재료비','현장경비','측량못 페인트 말뚝 표지판','expense'),
('safety','안전관리비','현장경비','안전조끼 안전화 라바콘','expense'),
('review_fee','성과심사비','현장경비','공공측량 성과 심사 수수료','expense'),
('printing','인쇄·제본비','현장경비','보고서 성과품 도면 출력','expense'),
('data_fee','자료구입비','현장경비','수치지도 항공사진 구입','expense'),
('equipment','장비비','장비·차량비','측량기기 유지비','expense'),
('equipment_rent','장비임차료','장비·차량비','GNSS 토탈스테이션 대여','expense'),
('repair','장비수리비','장비·차량비','고장 수리 부품 교체','expense'),
('calibration','장비검교정비','장비·차량비','GNSS 레벨기 성능검사 교정','expense'),
('parts','장비소모품비','장비·차량비','배터리 케이블 부속품','expense'),
('vehicle','차량비','장비·차량비','차량 유지 정비 세차 타이어','expense'),
('fuel','유류비','장비·차량비','주유 기름값 경유 휘발유 전기차 충전','expense'),
('vehicle_rent','차량임차료','장비·차량비','렌트 리스 이용료','expense'),
('parking','통행·주차비','장비·차량비','하이패스 톨게이트 주차장','expense'),
('auto_insurance','차량보험료','장비·차량비','자동차 보험','expense'),
('rent','임차료','사무·운영비','사무실 월세','expense'),
('maintenance','관리비','사무·운영비','건물 공용 관리비','expense'),
('utilities','수도광열비','사무·운영비','전기 수도 가스 한국전력','expense'),
('telecom','통신비','사무·운영비','전화 인터넷 데이터','expense'),
('supplies','소모품비','사무·운영비','사무용품 문구 토너 복사용지','expense'),
('software','소프트웨어사용료','사무·운영비','AutoCAD Microsoft 365 ChatGPT 구독','expense'),
('cloud','서버·클라우드비','사무·운영비','AWS EC2 RDS S3 도메인 호스팅','expense'),
('training','교육훈련비','사무·운영비','기술인 교육 직무 연수','expense'),
('service_fee','지급수수료','사무·운영비','세무사 법무사 노무사','expense'),
('relations','업무추진비','사무·운영비','거래처 식사 선물','expense'),
('promotion','광고홍보비','사무·운영비','홈페이지 홍보물','expense'),
('bid','입찰관련비','입찰·계약비','입찰정보 이용료 제안서 제작','expense'),
('guarantee','보증수수료','입찰·계약비','계약 선급금 하자 보증','expense'),
('membership','협회비','입찰·계약비','공간정보산업협회 회비','expense'),
('certification','등록·인증비','입찰·계약비','기업 인증 등록 갱신','expense'),
('liability','배상책임보험료','입찰·계약비','용역 손해배상 보험','expense'),
('stamp','인지·증지비','입찰·계약비','계약 인지대 증지','expense'),
('tax','세금·공과금','세금·금융비용','재산세 자동차세','expense'),
('loan_interest','대출이자','세금·금융비용','차입금 이자 원금 제외','expense'),
('bank_fee','금융수수료','세금·금융비용','이체 중도상환 수수료','expense'),
('credit_fee','대출보증료','세금·금융비용','신용보증기금 보증료','expense'),
('insurance','기타보험료','세금·금융비용','업무용 화재보험','expense'),
('executive_policy','임원보험료','보험·정산','대표자 보험 계약자와 수익자 확인 후 집계 기준 지정',NULL),
('saving_policy','보험자산·적립금','자산취득','저축성보험 적립분','exclude'),
('equipment_buy','측량·탐사장비 구입','자산취득','GNSS 탐사기 신규 취득','exclude'),
('vehicle_buy','차량 구입','자산취득','업무용 차량 취득','exclude'),
('computer_buy','전산장비 구입','자산취득','노트북 컴퓨터 서버 구입','exclude'),
('office_buy','사무집기 구입','자산취득','책상 사무용 가구 취득','exclude'),
('deposit_paid','보증금 지급','자금이동','임대차 보증금 납부','exclude'),
('deposit_return','보증금 회수','자금이동','임대차 반환','exclude'),
('loan_in','대출실행','차입금','대출금 입금 차입','exclude'),
('loan_out','대출원금상환','차입금','대출 종료 원금 완납 이자 제외','exclude'),
('internal_transfer','내부이체','자금이동','자사 계좌 간 이체','exclude'),
('card_clear','카드대금 정산','자금이동','사용내역 별도 집계 시 카드 결제대금','exclude'),
('tax_clear','세금정산','자금이동','부가세 원천세 정산','exclude'),
('temporary','임시자금','자금이동','가지급금 가수금 대표자 정산','exclude'),
('other','기타','기타','용도 확인 후 집계 기준 지정',NULL);
WITH added AS (
    INSERT INTO ops.settings_nodes(parent_id,code,name,node_type,ord)
    SELECT c.id,d.code,d.label,'value',100+d.seq FROM ops.settings_nodes c
    CROSS JOIN ledger_catalog d WHERE c.field_ref='finance.transaction_category'
    ON CONFLICT DO NOTHING RETURNING id,code
)
INSERT INTO fin.category_reporting(category_id,treatment)
SELECT a.id,d.treatment FROM added a JOIN ledger_catalog d USING(code) WHERE d.treatment IS NOT NULL;
INSERT INTO fin.category_detail(category_id,group_name,keywords)
SELECT v.id,d.group_name,d.keywords FROM ops.settings_nodes c JOIN ops.settings_nodes v ON v.parent_id=c.id
JOIN ledger_catalog d ON d.code=v.code WHERE c.field_ref='finance.transaction_category' AND v.node_type='value';
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0062_ledger_attribution")]
    operations = [migrations.RunSQL(SQL)]
