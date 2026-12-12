# GeoFlow GIS 데이터 모델 설계 원칙 v0.2

- 상태: 구현 기준 아키텍처
- 기준일: 2026-09-03
- 적용 범위: GeoFlow WebGIS, QGIS, QField, PostGIS tenant DB
- 상세 구현 전제: 운영 DB 적용은 별도 승인 없이 수행하지 않는다.

공통 공간 참조자료의 중앙 등록·원본 보관·향후 임시 소비 경계는
[중앙 GIS 공통 참조자료](gis-reference-datasets.md)를 따른다.
이는 `definition_code*`의 참조코드와 별도이며 프로젝트에 공통 원본을 복제하지 않는다.
사업지역 지도는 기존 프로젝트 `ext.gis_business_area`의 명시적인 점/면을 사용한다.
위치 미등록 프로젝트는 지도에서 제외하며 시설물 범위로 위치를 추정하지 않는다.

## 1. 목적
GeoFlow의 WebGIS, QGIS, QField가 하나의 GIS 데이터 모델을 사용하도록 하고, 기존 GeoFlow의 계약·프로젝트·직원·권한·이벤트 체계와 자연스럽게 연결한다.

GeoFlow Server/PostGIS를 데이터와 권한의 Source of Truth로 유지하며, QGIS/QField는 별도의 독립 DB 체계를 만들지 않는다.

## 2. 스키마 원칙
- 신규 GIS DB schema는 tenant DB 내부의 `gis` 하나만 사용한다.
- 기존 `ctr`, `hr`, `prj`, `ops` schema는 GIS 도입 때문에 재설계하지 않는다.
- 상수, 하수, 도로, 전기, 통신, 가스, 열배관 등 공간정보 도메인은 우선 `gis` schema 안에 수용한다.
- 200~300개 시설물 테이블까지 증가할 수 있음을 전제로 한다.
- 테이블 수 자체를 이유로 도메인별 schema를 선분리하지 않는다. 실제 운영상 경계가 명확해질 때만 재평가한다.

## 3. 기존 표준명 보존과 PostgreSQL 물리명
공공 GIS 및 기존 작업에서 사용하던 테이블·필드의 의미와 명칭을 최대한 보존한다.

예:
- 논리/표준명: `WTL_PIPE_LM`, `WTL_VALV_PS`, `SWL_PIPE_LM`
- PostgreSQL 물리명: `gis.wtl_pipe_lm`, `gis.wtl_valv_ps`, `gis.swl_pipe_lm`

PostgreSQL physical identifier는 lowercase unquoted를 기본으로 한다. Quoted uppercase identifier는 사용하지 않는다.

동일 원칙을 필드에도 적용한다.
- 표준명: `FTR_CDE`, `FTR_IDN`, `VAL_STD`
- 물리명: `ftr_cde`, `ftr_idn`, `val_std`

표준 대문자명은 metadata와 UI/Export에서 보존한다.

## 4. 기존 필드와 GeoFlow 확장 필드
- 기존 표준 필드명은 가능한 한 유지한다.
- 잘못된 데이터 타입까지 그대로 복제하지는 않는다. PostgreSQL/PostGIS에 적절한 타입을 사용한다.
- 문자열 규격처럼 구조화가 부족한 값은 원본 필드를 남기고 구조화 필드를 추가한다.

예:
- `val_std`: 원본/표준 규격 표현
- `val_std_h`: 가로
- `val_std_v`: 세로
- `val_std_d`: 깊이/높이 등 세 번째 차원

`_H`, `_V`, `_D`의 정확한 의미는 feature metadata에서 한글명·단위와 함께 정의한다.

## 5. 기존 GeoFlow 업무 스키마 참조
GIS에서 다음 정보를 별도로 복제하지 않는다.
- 계약: `ctr`
- 프로젝트: `prj`
- 직원/작업자: `hr`
- 운영설정/이벤트: `ops`

기존의 `PJ_CODE`, `WORKER` 같은 문자열/숫자 중복 저장은 신규 구조의 기준으로 삼지 않는다.

신규 GIS 데이터에서는 가능한 경우 다음과 같이 연결한다.
- `project_id` → 기존 GeoFlow 프로젝트
- `worker_id`, `created_by`, `updated_by` → 기존 GeoFlow 직원/사용자 식별자

기존 데이터 Import 시 `pj_code`, `worker` 원문은 필요하면 원본 lineage에 보존할 수 있다.

## 6. Tenant와 Project scope
GeoFlow는 중앙 Control DB + tenant별 독립 tenant DB 구조다. 따라서 tenant DB의 GIS 테이블에 `tenant_id`를 반복 저장하는 것을 기본 규칙으로 하지 않는다.

대신 feature별 scope를 metadata로 명확히 구분한다.
- `PROJECT`: 특정 프로젝트에서 생성·관리되는 데이터
- `TENANT`: tenant 공통 자산/기존 GIS 데이터
- `REFERENCE`: 기준/참조 데이터

프로젝트 귀속 데이터에는 `project_id`를 사용한다.

### Catalog 기반 GIS 자동 등록

프로젝트의 GIS 사용 여부를 별도 수동 등록 플래그로 중복 저장하지 않는다. 활성
`prj.scope_item`의 Catalog UUID를 중앙 `gis.definition_layer_catalog`와 결합하고,
프로젝트가 선택한 중앙 Group의 전체 Layer 및 개별 추가 항목을 합쳐 Final Layer Plan을
계산한다. Tenant가 Capability/Profile로 업무범위를 다시 해석하지 않는다.

- 업무범위 추가·삭제 결과는 다음 GIS 조회부터 Final Layer Plan에 반영한다.
- Group을 선택하면 그 Group에 연결된 모든 Layer가 포함된다.
- 업무범위도 Group도 개별 추가도 없으면 GIS 데이터 API는 fail-closed 한다.
- 업무범위에서 레이어가 빠져도 기존 GIS 시설물 행을 자동 삭제하지 않는다.

따라서 Catalog 편집은 업무 사실의 원본이고, 중앙 `gis.definition_layer_catalog`가
그 업무가 어떤 GIS Layer를 활성화하는지 정의한다. Tenant `scope_binding/capability*`는
제거한다. WebGIS, QGIS, QField는 중앙 서버가 계산한 동일한 Final Layer Plan을 사용한다.

QGIS가 향후 PostGIS에 직접 접근하는 경우에는 project-scoped View/RLS/short-lived role/proxy 중 검토된 방식을 사용해야 한다. 현재 단계에서 특정 방식을 데이터 모델에 강제하지 않는다.

## 7. 식별자와 감사 필드
- GeoFlow 내부 PK는 UUID `id`를 기본으로 한다.
- 기존 `GID`, `FTR_IDN` 등 외부/관리 식별자는 별도 필드로 유지한다.
- 날짜는 `date`, 시간은 `timestamptz`를 기본으로 한다.
- 필요 시 `created_at`, `updated_at`, `created_by`, `updated_by`를 추가한다.
- 외부 납품 형식이 문자열 날짜를 요구하면 Export 시 변환한다.

## 8. 중앙 Definition / Tenant Runtime
중앙 DB의 `gis.definition_*`가 Layer, Field, Form metadata, 참조코드, 조건 규칙,
그룹과 Catalog 연결의 유일한 원본이다. Layer와 Field 관계는 UUID로 식별하고,
물리 테이블명·표시명은 식별자로 사용하지 않는다.

Tenant에는 실제 시설물 행과 `prj.scope_item`, 최소 프로젝트 선택인
`gis.project_definition`만 남긴다. `meta_*`, `ref_code_*`, `profile*`,
`scope_binding`, `capability*` 정의 복제는 중앙 전환 후 제거한다.

## 9. QGIS/QField Materialization 원칙
QGIS/QField 구성 흐름은 다음과 같다.

`중앙 Final Layer Plan/Form Definition → 프로젝트별 QGIS/QField 구성 생성 → .qgs/.qgz/QField package → QGIS/QField`

즉 중앙 Definition은 Source of Truth이며, QGIS 프로젝트의 레이어·Form·Value Relation·Style 설정은 필요 시 materialize한다.

QGIS Plugin은 유지한다.
- GeoFlow 로그인
- 접근 가능한 프로젝트 선택
- 프로젝트/QGIS package 연동
- 동기화 및 전문 편집 UX
- 서버 통신

권한·업무규칙·민감정보는 Plugin에 두지 않는다.

## 10. 사업/지자체별 확장 필드
전면 EAV도, 전면 JSONB도 사용하지 않는다.

### Physical column 대상
- 공공 표준 핵심값
- 여러 사업에서 반복되는 값
- QGIS/QField에서 직접 입력하는 값
- 심볼/라벨/필터/통계에서 자주 쓰는 값
- 납품 핵심값

### Metadata/Profile 대상
- 필드 사용 여부
- 필수/선택
- Form 그룹/순서
- 코드 그룹
- 프로젝트별 활성화

### 제한적 확장 저장
- 임시/희소/원본보존 값은 `ext_data JSONB` 등으로 저장할 수 있다.
- 관계형 확장 값 저장 방식은 QField 오프라인 PoC 후 사용 범위를 확정한다.
- 여러 프로젝트에서 반복되는 확장필드는 physical column 승격을 검토한다.

## 11. 공통 측량 `gis.survey`
상수·하수·도로·전기·통신·가스·열배관별로 별도 survey 테이블을 만들지 않는다.

기존 `survey`와 `h_survey`는 공통 `gis.survey` 개념으로 통합한다.

기본 개념 필드:
- `id` UUID
- `project_id`
- `worker_id`
- `name`
- `code`, `survey_code`
- `survey_date`, `surveyed_at`
- `x`, `y`, `z`
- `geom`
- GNSS solution/quality/PDOP/antenna height 등
- 비고 및 원시 메타데이터

## 12. Survey raw/final lineage
측량 원시값과 보정/편집 후 값을 구분할 수 있어야 한다.

예:
- `raw_x`, `raw_y`, `raw_z`, `raw_geom`
- `x`, `y`, `z`, `geom`
- `raw_data JSONB`

원시값을 덮어쓰지 않고 최종값과 함께 보존하는 것을 기본 원칙으로 한다.

## 13. Survey와 시설물의 독립 관리 (2026-10-20 확정 변경)

측량점과 GIS 시설물 사이의 영속적인 target 매칭 관계는 두지 않는다.
시설물 생성상태·중복생성 방지·심도 계산은 프로젝트 범위 공간검색을 사용한다.
측량번호와 코드는 일반 속성이며 관계키가 아니다. Source와 raw/final lineage는
측량 영역 안에서 유지한다. Survey/Source 삭제는 시설물에 영향을 주지 않으며,
시설물 삭제는 Survey/Source에 영향을 주지 않는다. 일반 CRUD의 권한·revision·
스키마 검증은 그대로 적용한다. 상세 API/배포 계약은
[Survey source contract](gis-survey-lineage-contract-v1.md)를 따른다.

## 14. 공통 도로 기준 데이터 `gis.doro`
`gis.doro` 명칭을 유지한다.

`doro`는 정식 도로대장 납품 테이블이 아니라 지하시설물 관로를 측량할 때 도로상 위치를 판단하기 위한 공통 기준 공간데이터다.

기본 역할:
- 도로 경계/기준선 등 현장 기준 객체
- 관로의 도로상 상대 위치 판단
- 상수/하수/전기/통신/가스/열배관 공통 사용

향후 정식 도로대장(`RDL_*` 등)과는 별도 역할로 관리한다.

필요 시 다음을 둔다.
- `project_id`
- `source_type`
- `road_link_id` nullable: 향후 정식 도로 객체와 연결 가능

## 15. QC / Error
신규 표준 모델에는 `wtl_error`, `swl_error` 같은 오류 공간시설물 테이블을 만들지 않는다.

오류는 공간검색·거리·위상·속성 검증으로 계산한다.

다만 후속 QC workflow에서는 검수 이력을 위한 비시설물 audit table을 둘 수 있다.
- `qc_run`
- `qc_issue`

이는 오류 시설물 Layer가 아니라 검수 실행/발견/수정 이력을 보존하기 위한 테이블이다.

## 16. Import lineage
초기에는 `import_batch` 수준의 이력을 권장한다.
- 프로젝트
- 원본 파일/원본 시스템
- 중앙 Definition revision
- 작업자
- Import 일시
- 성공/실패/경고 건수
- 원본 파일 S3 위치 등

모든 성공 row의 원본/변환 값을 중복 저장하는 대규모 `import_log`는 초기 필수사항으로 두지 않는다. 오류/경고 row 중심 상세기록은 후속 구현에서 검토한다.

## 17. 초기 Feature Registry
초기 physical feature 종류는 사용자가 제공한 `DB테이블--.xlsx`의 상수/하수 테이블 종류를 기준으로 한다.

### 공통
- `gis.doro`
- `gis.survey` (`survey`, `h_survey` 통합)

### 상수
- `gis.wtl_etc_ps`
- `gis.wtl_fire_ps`
- `gis.wtl_flow_ps`
- `gis.wtl_manh_ps`
- `gis.wtl_pipe_lm`
- `gis.wtl_pipe_ps`
- `gis.wtl_plan_lm`
- `gis.wtl_sply_ls`
- `gis.wtl_valv_ps`

### 하수
- `gis.swl_conn_ls`
- `gis.swl_etc_ps`
- `gis.swl_manh_ps`
- `gis.swl_pipe_as`
- `gis.swl_pipe_lm`
- `gis.swl_pipe_ps`
- `gis.swl_side_ls`
- `gis.swl_spot_ps`

### 제외/통합
- `polygon`: 원본 비고에 따라 별도 표준시설물로 만들지 않고 `wtl_plan_lm` 사용
- `wtl_error`: 제외
- `swl_error`: 제외
- `survey`, `h_survey`: `gis.survey`로 통합

## 18. Geometry/SRID 원칙
기존 GeoFlow WebGIS의 저장 기준과 호환성을 유지하되, 각 신규 physical table의 geometry subtype(Point/LineString/Polygon)과 SRID는 실제 기존 DB/납품 Profile과 PoC로 검증 후 migration에 고정한다.

현재 registry에서 `_PS`는 Point, `_LM`/`_LS`는 Line 계열로 분류할 수 있으나, workbook 자체가 정확한 geometry subtype/SRID를 명시하지 않는 경우 최종 DDL에서 근거 없이 확정하지 않는다.

## 19. WebGIS / QGIS / QField 역할
### WebGIS
- 조회
- 프로젝트/레이어 현황
- 일반 편집
- 정위치 편집
- QC 표시

### QGIS
- 전문 편집
- 정위치/구조화 편집
- 대용량 공간 작업
- 성과품 제작 연계

### QField
- GNSS 현장측량
- 속성 입력
- 사진/현장조사
- 오프라인 작업 및 동기화

세 클라이언트는 동일한 GeoFlow GIS 데이터 모델과 project/catalog/group 문맥을 사용한다.

## 20. 구현 순서
1. 아키텍처 문서 + Feature Registry + 기본 GIS 화면
2. `gis` foundation metadata/ref/profile/survey/doro 설계
3. 실제 tenant DB를 복제한 disposable PostGIS에서 migration rehearsal
4. 상수 9개 physical table
5. 하수 8개 physical table
6. WebGIS 연결
7. QGIS 프로젝트 생성/Plugin 연결
8. QField package/offline PoC
9. 도로대장
10. 전기/통신/가스/열배관 순차 확장

## 21. 변경 통제
GIS schema 또는 데이터 모델을 변경할 때는 이 문서를 기준으로 한다.

특히 아래 변경은 문서 갱신 없이 임의로 수행하지 않는다.
- 신규 schema 분리
- 표준 테이블명 재명명
- survey 도메인별 분리
- tenant_id 반복 저장
- 전면 EAV 전환
- QGIS/QField 독립 DB 도입
- 운영 tenant DB migration 적용

## 최종 설계 문장
**GeoFlow GIS는 실제 시설물 행은 tenant `gis` schema에 격리하고, Layer/Field/Form/Reference/Rule/Group/Catalog 연결은 중앙 `gis.definition_*`에서 단일 관리한다. 중앙 서버가 Project + Catalog + Group + Project 선택으로 Final Layer Plan과 Final Form Definition을 계산하며 WebGIS/QGIS/QField는 이를 그대로 사용한다.**

## 22. 중앙 공통 업무정의 v3 (2026-09-17 확정 변경)

지자체 업무 규칙은 테넌트별로 복제하지 않는다. 중앙 DB의 `gis.definition_*`가 그룹,
추가 필드, 필드별 참조코드와 조건 규칙의 원본이다. 중앙 catalog L2와 레이어 연결은
기존 tenant scope_binding/capability_feature의 의미를 전환 시 검증해 초기화한다. 이후 업무정의
화면은 tenant 선택 없이 중앙만 수정한다. 공간 객체·사진·직원·프로젝트는 tenant에 남는다.

그룹명만 생성한 뒤 catalog 업무범위 → 기존 레이어 → 기존/추가 필드를 연결한다.
표준 Layer/Field 관계는 안정적인 UUID로 식별한다. `physical_name`은 저장 매핑이며
식별자가 아니다. 저장 타입·길이·precision·scale·nullable·default는 실제 Tenant
PostGIS schema를 기준으로 교정한다. 의미 타입과 Widget 타입은 별도로 중앙 관리한다.
추가 필드는 여러 레이어에 동일 UUID로 연결한다. 기본 순서와 그룹별 순서를 구분한다.
참조코드는 필드 선택 후 등록한다. '유형없음/레이어없음'은 미연결 상태의 UI 분류다.
조건 규칙은 별도 연결표로 관리하며 코드 FK와 순환 검증을 적용한다.

Final Layer Plan은 `prj.scope_item`의 Catalog 선택과 중앙 Layer binding, 중앙 Group,
프로젝트 선택을 합성한다. Final Form Definition은 표준 필드와 추가 필드를 동일한
응답 구조로 정규화하고 Code UUID와 Rule UUID 관계, 최종 순서, flags, layout, revision을
제공한다. QGIS/QField package와 서버 쓰기 검증도 이 결과만 사용한다.

`import_batch.profile_id`는 Definition revision으로 전환한 뒤 Tenant의 `meta_*`, `ref_code_*`, `profile*`, `scope_binding`,
`capability*`와 구 Form 테이블을 CASCADE 없이 제거한다. 프로젝트 선택·추가·전용 항목은
Tenant `gis.project_definition` 한 테이블에 중앙 UUID만 저장하며 Definition 복제본은 두지 않는다.
프로젝트마다 공통 정의를 복제하지 않으며 프로젝트 전용 항목만 해당 행에 보관한다.

### 그룹 전체 연결과 실행 범위 (2026-09-16 보완)
프로젝트의 그룹 선택은 그룹 전체 레이어·항목에 대한 참조다. 구성 화면은 모든 연결
레이어를 표시하고 개별 중앙 필드 추가도 허용한다. 실행 API의 Final Layer Plan 역시
선택한 Group의 모든 레이어를 포함한다. 단, 시설물 행 접근은 계속 프로젝트 권한과
`project_id` 범위로 서버에서 제한하며 다른 프로젝트의 데이터 권한을 확장하지 않는다.

### Survey 최종 속성 저장 계약

원본 raw_x/raw_y/raw_z/raw_crs는 보존하며, 서버가 survey_no/type/x/y/z를
확정한다. geom은 EPSG:4326, 평면 X는 Easting, Y는 Northing이다. 위경도
입력의 최종 평면좌표는 명시적 또는 검증된 프로젝트 Source의 투영 CRS를 사용하며
임의의 TM 구역을 기본값으로 두지 않는다. 번호는 프로젝트·측량일 기준으로 잠금과
고유 제약을 적용하고 Source revision 시 유지한다. 상세 규칙·운영 조사·검증 상태는
[Survey lineage contract](gis-survey-lineage-contract-v1.md)를 따른다.

참조코드의 프로젝트 GIS 업무범위별 적용은
[GIS 참조코드 적용그룹](gis-reference-code-groups.md)을 따른다.
중앙 코드/그룹과 Tenant L2별 연결을 사용하며 Form 상속 그룹 선택과 분리한다.

### 선택·방향 계산·회전 편집

기존 중앙 필드 설정을 통한 선택 기반 방향각 계산과 QGIS 미리보기·저장 경계는
[GIS 방향 편집](gis-direction-editing.md)을 따른다. 기존 `ang_dir` 필드를 재사용하고 물리 스키마나 영구 시설물 관계를 추가하지 않는다.

The [QC & Structure local pilot](gis-qc-structure-pilot.md) is an independent
experimental QGIS plugin. Its disposable outputs do not replace the canonical
GIS data model or establish a server-side QC/structure contract.
In the pilot, pipe depth statistics consume the stored numeric values of an
explicitly selected water-depth layer (repository evidence: `wtl_pipe_ps.pip_dep`),
without recalculating from Survey or Z. Local revisioned code books and Profiles
are embedded in disposable output provenance and do not modify central definitions.
