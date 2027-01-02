"""GIS design pricing, based on the supplied 2026 2-zone design workbook.

A small, fixed expression graph computes values on the server and emits the
same expressions as Excel formulas. No submitted expression is evaluated.
"""
from decimal import Decimal as D, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
from io import BytesIO

from django.core.exceptions import ValidationError
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

CUTS = {1000: "천 원", 10000: "만 원", 100000: "십만 원", 1000000: "백만 원"}
DEFAULT_CUT = 100000
FACILITIES = {
    "water": ("상수도", "1.1"), "sewer": ("하수도", ".73"),
    "gas": ("가스", "1.03"), "power": ("전기", ".85"),
    "telecom": ("통신", ".85"), "heat": ("난방", "1"),
    "oil": ("송유관", "1"), "road": ("도로", ".85"),
}
PT = ("밀집시가지", "시가지", "평지", "산지", "산악지")
DB = ("밀집시가지", "시가지", "교외지", "농경지", "구릉지", "산악지")
LINES = {"exposed": "노출관로(실시간) 측량", "detect": "관로 조사/탐사", "survey": "관로 조사"}
DEFAULT_RATE_SOURCE = "2026년 제공 설계내역서"
PRICES = {
    "senior": ("고급기술자", 289265), "middle": ("중급기술자", 251596),
    "junior": ("초급기술자", 215609), "tech": ("중급기능사(측량)", 235899),
    "assistant": ("초급기능사(측량)", 200786), "cartographer": ("중급기능사(지도제작)", 242957),
    "laborer": ("보통인부", 172068), "engineer": ("정보처리기사", 249574),
    "pin": ("표시핀", 8000), "detector": ("지하매설물탐지기", 7700000),
    "software": ("입출력 S/W", 5100000), "pc": ("컴퓨터", 445454),
    "monitor": ("모니터", 153636),
}
SHEETS = ("갑지", "총괄내역서", "사업물량", "일위대가", "기준점_산출근거",
          "DB_대가산출근거", "별첨표지", "노임단가", "재료비및기계비", "심사표지", "성과심사비")


def require(ok, message):
    if not ok:
        raise ValidationError(message)


def number(value, label, low=0, high=100000, places=3):
    try:
        n = D(str(value))
        require(n.is_finite() and low <= n <= high and n == n.quantize(D(10) ** -places),
                f"{label} 범위 또는 소수 자릿수를 확인하세요.")
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"{label} 숫자를 확인하세요.")
    return n


def string(value, label, limit=160):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit and "\x00" not in value,
            f"{label} 입력을 확인하세요.")
    return value.strip()


def terrain(values, labels):
    require(isinstance(values, list) and len(values) == len(labels), "지형 항목을 확인하세요.")
    result = [number(v, label, high=100, places=2) for v, label in zip(values, labels)]
    require(sum(result) == 100, "지형별 비율의 합은 100%여야 합니다.")
    return result


def default_inputs():
    return {
        "project": "", "service": "GIS DB구축 용역", "recipient": "",
        "year": 2026, "rate_source": DEFAULT_RATE_SOURCE,
        "rates": {k: v for k, (_, v) in PRICES.items()},
        "facilities": [{"kind": "water", "exposed": "", "joint_count": 1}],
        "point_length": "", "cut_unit": DEFAULT_CUT,
        "area": "1", "spacing": "500", "point_terrain": [0,100,0,0,0],
        "map_terrain": [0,100,0,0,0,0], "overhead": "110", "fee": "20",
    }


def validate(data):
    require(isinstance(data, dict), "설계 입력을 확인하세요.")
    clean = {k: string(data.get(k), label) for k, label in
             (("project","사업명"),("service","용역명"),("recipient","수신처"),("rate_source","단가 출처"))}
    cut = int(number(data.get("cut_unit", DEFAULT_CUT), "절사 단위", 1000, 1000000, 0))
    require(cut in CUTS, "절사 단위를 선택하세요.")
    clean["cut_unit"] = cut
    clean["year"] = int(number(data.get("year"), "단가 연도", 2000, 2100, 0))
    require(isinstance(data.get("rates"), dict) and set(PRICES).issubset(data["rates"]), "단가표 전체를 입력하세요.")
    clean["rates"] = {k: int(number(data["rates"][k], label, 1, 10**10, 0)) for k,(label,_) in PRICES.items()}
    if clean["year"] != 2026 or any(clean["rates"][k] != default for k,(_,default) in PRICES.items()):
        require(clean["rate_source"] != DEFAULT_RATE_SOURCE, "변경 단가의 실제 출처를 입력하세요.")
    facilities = data.get("facilities")
    require(isinstance(facilities, list) and 1 <= len(facilities) <= len(FACILITIES)+1, "시설물은 1~9종 선택하세요.")
    kinds = set()
    clean["facilities"] = []
    for f in facilities:
        require(isinstance(f, dict) and isinstance(f.get("kind"), str) and (f["kind"] in FACILITIES or f["kind"] == "other")
                and f["kind"] not in kinds, "시설물 종류는 중복할 수 없습니다.")
        kinds.add(f["kind"])
        joint = f.get("joint_count")
        item = {"kind": f["kind"], **{
            k: number(0 if f.get(k) in (None, "") else f[k], label)
            for k, label in LINES.items()
        }, "joint_count": int(number(1 if joint in (None, "") else joint,
                                     "공동구축 종류 수", 1, len(facilities), 0))}
        if f["kind"] == "other":
            item["name"] = string(f.get("name"), "기타 시설물명", 32)
            require(item["name"] not in {label for label, _ in FACILITIES.values()},
                    "목록에 있는 시설물은 해당 종류를 선택하세요.")
            basis = f.get("basis")
            require(isinstance(basis, str) and basis in FACILITIES and basis != "road",
                    "기타 시설물의 적용 기준을 선택하세요.")
            item["basis"] = basis
        require(sum(item[k] for k in LINES) > 0, "시설물마다 양의 사업 연장을 입력하세요.")
        if f["kind"] == "road":
            require(not item["exposed"] and not item["detect"], "도로는 원본 기타(선형) 조사만 적용할 수 있습니다.")
        clean["facilities"].append(item)
    mode = data.get("point_mode", "legacy")
    require(mode in ("auto", "manual", "none", "legacy"), "기준점 산출 방식을 확인하세요.")
    clean["point_mode"] = mode
    point = data.get("point_length") if mode == "legacy" else 0
    if mode == "auto":
        kind = data.get("point_source")
        require(isinstance(kind, str) and kind in kinds, "기준 연장 시설물을 선택하세요.")
        clean["point_source"] = kind
        point = sum(f[k] for f in clean["facilities"] if f["kind"] == kind for k in LINES)
    elif mode == "manual":
        clean["point_count"] = int(number(data.get("point_count"), "기준점 수량", 1, 100000, 0))
    clean["point_length"] = number(0 if point in (None, "") else point, "기준점 측량 연장")
    for key, label in (("area","도면 제작 면적"),
                       ("spacing","점간거리"),("overhead","제경비"),("fee","기술료")):
        value = 500 if key == "spacing" and mode in ("none", "manual") else data.get(key)
        clean[key] = number(value, label, low=1 if key=="spacing" else 0,
                            high=200 if key in ("overhead","fee") else 100000)
    total_length = sum(f[k] for f in clean["facilities"] for k in LINES)
    require(clean["point_length"] <= total_length, "기준점 연장이 전체 작업 연장을 초과합니다.")
    clean["point_terrain"] = terrain(data.get("point_terrain"), PT) if mode != "none" else [0]*len(PT)
    clean["map_terrain"] = terrain(data.get("map_terrain"), DB)
    return clean


class N:
    """Numeric value plus Excel expression referencing fixed, generated cells."""
    def __init__(self, value, expr=None):
        self.v = D(str(value))
        self.e = expr if expr is not None else format(self.v, "f")

    def op(self, other, symbol, func):
        other = numeric(other)
        return N(func(self.v, other.v), f"({self.e}{symbol}{other.e})")

    def __add__(self, other): return self.op(other, "+", lambda a,b:a+b)
    __radd__ = __add__
    def __sub__(self, other): return self.op(other, "-", lambda a,b:a-b)
    def __rsub__(self, other): return numeric(other)-self
    def __mul__(self, other): return self.op(other, "*", lambda a,b:a*b)
    __rmul__ = __mul__
    def __truediv__(self, other): return self.op(other, "/", lambda a,b:a/b)
    def __rtruediv__(self, other): return numeric(other)/self


def numeric(n):
    return n if isinstance(n,N) else N(n)


def rounding(n, places=0, mode=ROUND_DOWN):
    n = numeric(n)
    func = {ROUND_DOWN:"TRUNC", ROUND_HALF_UP:"ROUND"}[mode]
    return N(n.v.quantize(D(1).scaleb(-places), rounding=mode), f"{func}({n.e},{places})")


def extreme(func, *args):
    args = list(map(numeric,args))
    return N((min if func=="MIN" else max)(a.v for a in args), f"{func}({','.join(a.e for a in args)})")


def choose(a, symbol, b, yes, no):
    a,b,yes,no = map(numeric,(a,b,yes,no))
    ok = {"<":a.v<b.v, ">":a.v>b.v, "=":a.v==b.v}[symbol]
    return N((yes if ok else no).v, f"IF({a.e}{symbol}{b.e},{yes.e},{no.e})")


def json_value(v):
    if isinstance(v, D):
        return format(v, "f")
    if isinstance(v, dict):
        return {k:json_value(a) for k,a in v.items()}
    if isinstance(v, list):
        return [json_value(a) for a in v]
    return v


class Graph:
    def __init__(self):
        self.sheets = {s: [] for s in SHEETS}
        self.formulas = {}
        self.numeric_cells = set()

    def row(self, sheet, *values):
        row = len(self.sheets[sheet])+1
        self.sheets[sheet].append([json_value(v.v if isinstance(v,N) else v) for v in values])
        refs = []
        for i, v in enumerate(values,1):
            cell = f"{get_column_letter(i)}{row}"
            if isinstance(v,N):
                self.formulas[sheet,cell] = "="+v.e
            if isinstance(v,(N,D,int)):
                self.numeric_cells.add((sheet,cell))
                refs.append(N(v.v if isinstance(v,N) else v, f"'{sheet}'!{cell}"))
            else:
                refs.append(v)
        return refs

    def entry(self, sheet, name, value, unit=""):
        return self.row(sheet, name, value, unit)[1]


def facility_info(f):
    if f["kind"] == "other":
        return f["name"], FACILITIES[f["basis"]][1]
    return FACILITIES[f["kind"]]


def fmt(value):
    if isinstance(value, N):
        value = value.v
    if isinstance(value, (D, int)):
        return format(value, ',.6f').rstrip('0').rstrip('.')
    return str(value)


def table(header, rows):
    return {"header": header.split("|"), "rows": [[fmt(v) for v in row] for row in rows]}


# Reference rows in the supplied 2026 workbook, independent of printed page order.
REFERENCES = {
    "point": ("9-1-5", "6~22", "기준점_산출근거", "4~56"),
    "line": ("9-5-4 · 7. 가", "23~79", "DB_대가산출근거", "4~154"),
    "7. 나": ("9-5-4 · 7. 나", "80~98", "DB_대가산출근거", "155~182"),
    "7. 다": ("9-5-4 · 7. 다", "99~117", "DB_대가산출근거", "183~207"),
    "5. 가": ("9-5-4 · 5. 가", "118~136", "DB_대가산출근거", "208~231"),
}


def cost_rows(rows):
    result = table("", rows)["rows"]
    for row in result:
        if row[0]:
            row[3:11] = ["-" if v in ("", "0") else v for v in row[3:11]]
    return result


class DesignPages:
    def __init__(self, prices, rates):
        self.names = {k: v[0] for k, v in prices.items()}
        self.rates = rates
        self.summary = []
        self.units = []
        self.bases = []
        self.roles = {}
        self.materials = {}
        self.equipment = []

    def process(self, label, unit, qty, components, totals, days, details, equipment,
                reference, material, machine_days, machine_price, detect, raw_machine):
        index = len(self.units) + 1
        ref = f"제{index}호표"
        key, basis = reference
        clause, unit_rows, sheet, source_rows = REFERENCES[key]
        self.summary.append([label, qty, unit, *[x for pair in zip(components, totals) for x in pair],
                             sum(components), sum(totals), ref])
        body = []
        for role, amount in zip(days, details):
            if not days[role].v:
                continue
            self.roles.setdefault(role, []).append(str(index))
            body.append([self.names[role], days[role], "인", "", "", self.rates[role], amount,
                         "", "", self.rates[role], amount, ""])
        if material:
            self.materials.setdefault("pin", []).append(str(index))
            body.append([self.names["pin"], 1, "개", material, material, "", "", "", "",
                         material, material, ""])
        if equipment:
            keys = ("detector",) if detect else ("pc", "monitor", "software")
            for key in keys:
                self.materials.setdefault(key, []).append(str(index))
            for name, rate, amount in equipment:
                body.append([name, machine_days, "일", "", "", "", "", rate, amount, rate, amount, ""])
            self.equipment.append([ref, "탐지기" if detect else "PC 및 S/W", machine_price,
                                   machine_days, equipment[0][1], equipment[1][1], components[2]])
            basis.append("장비 구입가 "+fmt(machine_price)+"원 × 90% ÷ (5년 × 278일) = 일 상각비 "+
                         fmt(equipment[0][1])+"원  /  구입가 × 10% ÷ 365일 = 일 유지관리비 "+
                         fmt(equipment[1][1])+"원"+(" (일 단가 절사 전)" if raw_machine else " (원 미만 절사)"))
        body.extend([[""] * 12 for _ in range(15-len(body))])
        body.append(["합계", "", "", "", components[0], "", components[1], "", components[2],
                     "", sum(components), ""])
        title = f"{ref}　{label}　(1{unit}당)"
        self.units.append(dict(section="일위대가", title="일위대가표", subtitle=title,
                               grid=cost_rows(body), source=f"원본 「일위대가」 {unit_rows}행"))
        note = {"7. 다": "원본 설명과 계수가 달라 L199의 산식을 따릅니다.",
                "5. 가": "원본 설명과 연산이 달라 F223~I223처럼 지형계수를 곱합니다."}.get(key, "")
        self.bases.append(dict(section="basis", title="대가 산출근거", subtitle=title,
                               reference=f"2026년 건설표준품셈 {clause}", blocks=basis,
                               source=f"원본 「{sheet}」 {source_rows}행", note=note))

    def labor_blocks(self, data):
        groups = [
            ("측량기술자", "한국공간정보산업협회 「2025년도 측량업체 임금실태조사 결과 공표」"),
            ("정보처리기사", "한국엔지니어링협회 「2025년도 엔지니어링업체 임금실태조사 결과 공표」 · 원본 노임단가 D27 → J18"),
            ("보통인부", "대한건설협회 「2026년 상반기 적용 건설업 임금실태조사 보고서」 · 직종번호 1002 · 원본 노임단가 D26"),
        ]
        categories = {"engineer": (1, "정보통신 부문 초급기술자"), "laborer": (2, "보통인부 · 측량 보조"),
                      "cartographer": (0, "기능계 · 지도제작"), "tech": (0, "기능계 · 측량"),
                      "assistant": (0, "기능계 · 측량")}
        rows = [[] for _ in groups]
        standard = data["year"] == 2026 and data["rate_source"] == DEFAULT_RATE_SOURCE
        for key, ids in self.roles.items():
            group, grade = categories.get(key, (0, "기술계 · 측량"))
            rows[group].append((self.names[key], grade if standard else "입력 단가",
                                self.rates[key], ", ".join(ids)))
        blocks = []
        for (name, source), items in zip(groups, rows):
            if items:
                block = table("직종|적용 기준|적용 노임단가 (원/인·일)|적용 일위대가 번호", items)
                block["heading"] = name + " 적용 노임단가"
                block["source"] = (source + " · 2026. 1. 1. 적용" if standard else
                                   f'{data["year"]}년 · {data["rate_source"]}')
                blocks.append(block)
        return blocks

    def finish(self, costs, data):
        pages = []
        for start in range(0, len(self.summary), 12):
            grid = self.summary[start:start+12]
            grid.extend([[""] * 12 for _ in range(10-len(grid))])
            pages.append(dict(section="총괄내역서", title="총괄내역서", grid=cost_rows(grid)))
        material, labor, expense, direct, overhead, fee, net, tax, gross, final = map(fmt, costs)
        oh, tech = fmt(data["overhead"]), fmt(data["fee"])
        pages[-1].update(
            subtotal=cost_rows([["직접비 소계", "", "", "", material, "", labor, "", expense, "", direct, ""]])[0],
            fees=[("제경비", oh, f"노무비 × {oh}%", overhead),
                  ("기술료", tech, f"(노무비 + 제경비) × {tech}%", fee),
                  ("공급가액", "", "직접비 소계 + 제경비 + 기술료", net),
                  ("부가가치세", "10", "공급가액 × 10%", tax),
                  ("총계", "", "공급가액 + 부가가치세 (원 미만 절사)", gross),
                  ("최종 적용금액", "", f'총계에서 {data["cut_unit"]:,}원 미만 절사', final)],
            source=f"원본 「총괄내역서」 4~24행　 /　 일위대가표 {len(pages)+1}~{len(pages)+len(self.units)}쪽")
        for i, (unit, basis) in enumerate(zip(self.units, self.bases), 1):
            unit["source"] += (f"　 /　 수량 근거 {len(pages)+len(self.units)+i}쪽"
                               f"　 /　 노임단가 {len(pages)+2*len(self.units)+1}쪽")
            basis["source"] += f"　 /　 적용 결과 {len(pages)+i}쪽"
        pages.extend(self.units)
        pages.extend(self.bases)
        pages.append(dict(section="labor", title="적용 노임단가", blocks=self.labor_blocks(data)))
        rows = [(self.names[k], self.rates[k], ", ".join(ids)) for k, ids in self.materials.items()]
        blocks = [table("품목|적용 가격 (원)|적용 일위대가 번호", rows)] if rows else []
        pages.append(dict(section="material", title="재료비 및 기계경비", blocks=blocks,
                          source=f'{data["year"]}년 · {data["rate_source"]}　 /　 원본 「재료비및기계비」 및 「DB_대가산출근거」'))
        for start in range(0, len(self.equipment), 10):
            if start:
                blocks = []
                pages.append(dict(section="material", title="기계경비 계속", blocks=blocks))
            blocks.append("기계경비 = 사용 일수 × 일 상각비 + 사용 일수 × 일 유지관리비")
            blocks.append(table("공정|장비|구입가|일수|일 상각비|일 유지관리비|경비 합계",
                                self.equipment[start:start+10]))
        return pages


def build(raw):
    data = validate(raw)
    g = Graph()
    cover, summary, inputs, unit, points, db, annex, labor, material, review_cover, review = SHEETS
    for s in (cover,annex,review_cover):
        g.row(s, s)
        for label,key in (("사업명","project"),("용역명","service"),("수신처","recipient"),("단가 연도","year"),("단가 출처","rate_source")):
            g.row(s,label,data[key])
    g.row(inputs,"사업물량","수량","단위")
    g.row(inputs,"품셈 기준","2026년 제공 원본 / 축척 1:1000")
    mode = data["point_mode"]
    facility_quantities = []
    for f in data["facilities"]:
        label, _ = facility_info(f)
        g.row(inputs, label)
        if f["kind"] == "other":
            g.row(inputs, "적용 기준", FACILITIES[f["basis"]][0])
        lengths = {k: g.entry(inputs, "도로 선형 조사" if f["kind"] == "road" else title, f[k], "km")
                   for k, title in LINES.items() if f[k]}
        length = g.entry(inputs, "시설물 총연장", sum(lengths.values()), "km")
        if mode == "auto" and data["point_source"] == f["kind"]:
            point_source, point_label = length, label
        joint = g.entry(inputs, "공동구축 종류 수", f["joint_count"], "종")
        facility_quantities.append((lengths, length, joint))

    g.row(inputs, "공통 작업량", "수량", "단위")
    vals = {k:g.entry(inputs,label,data[k],u) for k,label,u in (
        ("area","사업 면적","㎢"),
        ("overhead","제경비","%"),("fee","기술료","%"))}
    if mode in ("legacy", "auto"):
        if mode == "auto":
            g.row(inputs, "기준 연장 시설물", point_label)
        vals["point_length"] = g.entry(inputs, "기준점 측량 연장", point_source if mode == "auto" else data["point_length"], "km")
        vals["spacing"] = g.entry(inputs, "점간거리", data["spacing"], "m")
    g.row(labor,"직종","원/인")
    g.row(material,"품명","원")
    for sheet in (cover, review_cover, review):
        g.row(sheet, "성과심사비", "추후 산정 · 설계금액 제외")
    rates = {k:g.entry(labor if i<8 else material,label,data["rates"][k])
             for i,(k,(label,_)) in enumerate(PRICES.items())}

    def terrain_cells(name, values, labels):
        g.row(inputs, name, "비율 (%)")
        return [g.entry(inputs,label,value,"%") for label,value in zip(labels,values)]

    pages = DesignPages(PRICES, rates)
    factors_used = {}

    def weight(sheet, name, refs, factors, places):
        factor = g.entry(sheet,name,rounding(sum(n*D(f)/100 for n,f in zip(refs,factors)),places))
        labels = PT if sheet == points else DB
        terms = [f"{label} {fmt(n)}% × {fmt(D(f))}" for label,n,f in zip(labels,refs,factors) if n.v]
        factors_used[factor] = " + ".join(terms) + " → " + fmt(factor)
        return factor

    gis_refs = terrain_cells("GIS 구축", data["map_terrain"], DB)
    map_factor = weight(db,"공통 도면 지형계수",gis_refs,(".71",".71",".78","1","1.06","1.16"),3)
    if mode == "none":
        del g.sheets[points]
    else:
        point_refs = terrain_cells("기준점 측량", data["point_terrain"], PT)
        pt = weight(points,"기준점 지형계수",point_refs,("1.3","1.15","1","1.1","1.2"),3)
        if mode == "manual":
            direct_count = g.entry(inputs, "기준점 직접 입력", data["point_count"], "점")
            count = g.entry(points, "4급 기준점 수량", direct_count, "점")
        else:
            count = g.entry(points,"4급 기준점 수량",choose(vals["point_length"],">",0,extreme("MAX",2,rounding(vals["point_length"]*1000/vals["spacing"],0,ROUND_HALF_UP)),0),"점")
        work = g.entry(points,"작업량 계수",extreme("MIN",D("1.8"),extreme("MAX",D(".9"),rounding(D(".8")+30/(count+10),3))))
    g.row(unit,"공정","직종/비목","수량","단가","금액")
    g.row(summary,"공정","단위","수량","재료 단가","노무 단가","경비 단가","재료비","노무비","경비","합계")
    rows = []
    costs = []
    def add(label,u,qty,days,basis,mat=0,machine_days=None,machine_price=None,raw_machine=False,detect=False):
        amounts = []
        for role,duration in days.items():
            refs = g.row(unit,label,PRICES[role][0],duration,rates[role],rounding(duration*rates[role]))
            amounts.append(refs[-1])
        machine = []
        equipment = []
        if machine_days is not None:
            for name,rate in (("상각비",machine_price*9/13900),("유지관리비",machine_price/3650)):
                if not raw_machine: rate = rounding(rate)
                amount = machine_days*rate
                if not detect: amount = rounding(amount)
                machine.append(g.row(unit,label,name,machine_days,rate,amount)[-1])
                equipment.append((name,rate,machine[-1]))
        if isinstance(mat,N):
            mat=g.row(unit,label,"재료비",1,mat,mat)[-1]
        components = [numeric(mat),numeric(sum(amounts)),numeric(sum(machine))]
        totals = [rounding(n*qty) for n in components]
        ref = g.row(summary,label,u,qty,*components,*totals,sum(totals))
        costs.append(ref[6:9])
        if qty.v:
            pages.process(label, u, qty, components, totals, days, amounts, equipment, basis,
                          mat, machine_days, machine_price, detect, raw_machine)
        rows.append({"item":label,"unit":u,"qty":format(qty.v,"f"),"price":int(sum(n.v for n in components)),
                     "amount":int(sum(n.v for n in totals))})

    if mode != "none":
        if mode == "legacy" and not data["point_length"]:
            g.row(cover, "기준점 측량", "미산정")
            g.row(points, "기준점 측량", "미산정")
        point_days={}
        # Standard daily crew, in the same order as point_roles.
        point_roles = ("senior", "middle", "junior", "assistant", "laborer")
        standard = [
            ("계획준비","내업",2,1,2,2,0,0), ("답사선점","외업",3,D("0.5"),1,1,0,2),
            ("관측","외업",20,1,1,1,2,0), ("계산","내업",5,1,1,2,0,0),
            ("정리점검","내업",3,1,1,0,0,0),
        ]
        point_rows = []
        for i,k in enumerate(point_roles,3):
            a,b = [sum(r[2]*r[i] for r in standard if r[1]==kind) for kind in ("내업","외업")]
            inner=rounding(pt*work*a/150,2); outer=rounding(pt*work*b/150,2)
            point_days[k]=g.row(points,PRICES[k][0],inner,outer,inner+outer)[-1]
            point_rows.append([PRICES[k][0], f"{fmt(a)} × C → {fmt(inner)}",
                               f"{fmt(b)} × C → {fmt(outer)}", point_days[k]])
        basis = "point", [
            "작업별 일수 × 하루 기준 인원",
            table("작업|구분|일수|고급기술자|중급기술자|초급기술자|초급기능사|보통인부",standard),
            "지형계수 K = "+factors_used[pt],
            f"작업량 P = 0.8 + 30 ÷ ({fmt(count)} + 10) → {fmt(work)} (하한 0.9, 상한 1.8)",
            f"C = {fmt(pt)} × {fmt(work)} ÷ 150　·　내업과 외업을 각각 소수 둘째 자리까지 남긴 뒤 합산",
            table("직종|내업|외업|합계 (인)",point_rows)]
        add("4급 기준점 설치·측량","점",count,point_days,basis,mat=rates["pin"])
    def editing(section, terrain_text, formula, duration, shares):
        days = {}
        rows = []
        for role, share in shares.items():
            value = duration * share / 100
            days[role] = value if section == "5. 가" else rounding(value,2)
            rows.append((PRICES[role][0], fmt(duration)+" × "+str(share)+"%", days[role]))
        return days, (section, ["축척 1:1,000",
                      "지형계수 = "+terrain_text, "작업일수 = "+formula+" → "+fmt(duration),
                      table("직종|작업일수 × 참여비율|수량 (인)",rows)])
    computer = rates["pc"]+rates["monitor"]+rates["software"]
    crew=("middle","junior","tech","assistant")
    for f, (lengths, length, joint) in zip(data["facilities"], facility_quantities):
        label,coef = facility_info(f)
        terrain_factor=weight(db,label+" 지형계수",gis_refs,("1.68","1",".78",".65",".65",".65"),2)
        coefficient=g.entry(db,label+" 시설물 계수",D(coef))
        adjusted=g.entry(db,label+" 1km 보정 연장",terrain_factor*coefficient*1000,"m")
        joint_m=g.entry(db,label+" 공동구축 위치측량 보정 연장",rounding(adjusted*(1-D(".03")*(joint-1))),"m")
        length_text = f"1,000 m × {fmt(terrain_factor)} × 시설물계수 {fmt(coefficient)} = {fmt(adjusted)} m"
        for kind,title in LINES.items():
            if kind not in lengths:
                continue
            if f["kind"] == "road":
                title = "선형 조사"
            jobs=[("자료수집·준비",1000,(1,1,0,0),adjusted),
                  ("조사편집",511,(1,2,1,0),adjusted),("원도작성",1044,(0,2,2,0),adjusted),
                  ("대장·속성 DB",600,(1,2,1,0),adjusted)]
            if kind=="detect": jobs.append(("매설 위치측량",458,(1,2,1,3),joint_m))
            if kind=="exposed": jobs.append(("노출 위치측량",86,(1,1,0,0),joint_m))
            by_role={k:[] for k in crew}
            job_rows = []
            for job,speed,team,m in jobs:
                refs=g.row(db,label+" "+title+" / "+job,*[rounding(m*n/speed,2) for n in team])
                job_rows.append([job, m, speed, *[f"{n} → {fmt(v)}" for n,v in zip(team,refs[1:])]])
                for k,ref in zip(crew,refs[1:]): by_role[k].append(ref)
            days={k:sum(v) for k,v in by_role.items()}
            days["senior"]=rounding(sum(days.values())/10,2)
            basis = "line", ["지형계수 = "+factors_used[terrain_factor],
                     length_text, f"위치측량 보정 = {fmt(adjusted)} × (1 − 0.03 × ({fmt(joint)} − 1)) → {fmt(joint_m)} m",
                     "하루 인원 → 투입 인원 = 하루 인원 × 연장 ÷ 일 작업량 (소수 셋째 자리부터 버림)",
                     table("작업|연장 (m)|m/일|중급기술자|초급기술자|중급기능사|초급기능사",job_rows),
                     "작업계획 고급기술자 = ("+" + ".join(fmt(days[k]) for k in crew)+") ÷ 10 → "+fmt(days["senior"])+"인",
                     table("직종|작업별 합산 수량 (인)",[(PRICES[k][0],v) for k,v in days.items()])]
            add(label+" "+("선형 조사" if f["kind"]=="road" and kind=="survey" else title),"km",lengths[kind],days,basis,
                machine_days=rounding(adjusted/458,2) if kind=="detect" else None,
                machine_price=rates["detector"],detect=kind=="detect")
        edit=adjusted/800
        days,basis = editing("7. 나", factors_used[terrain_factor], "("+length_text+") ÷ (100 × 8)",
                              edit, {"senior":10,"engineer":10,"cartographer":100})
        add(label+" 정위치편집","km",length,days,basis,machine_days=rounding(edit,2),machine_price=computer)
        structure=rounding(adjusted/1120,2)
        days,basis = editing("7. 다", factors_used[terrain_factor], "("+length_text+") ÷ (140 × 8)",
                              structure, {"senior":10,"engineer":60,"cartographer":30})
        add(label+" 구조화편집","km",length,days,basis,machine_days=structure,machine_price=computer)
    drawing=map_factor/D(".1528")
    days,basis = editing("5. 가", factors_used[map_factor], fmt(map_factor)+" ÷ (0.0191 × 8)",
                         drawing, {"senior":20,"junior":25,"engineer":5,"cartographer":50})
    add("도로 및 지하시설물도 제작편집","㎢",vals["area"],days,basis,
        machine_days=drawing,machine_price=computer,raw_machine=True)
    totals=[g.entry(summary,label,sum(c[i] for c in costs)) for i,label in enumerate(("재료비 소계","노무비 소계","경비 소계"))]
    direct=g.entry(summary,"직접비 소계",sum(totals))
    overhead=g.entry(summary,"제경비",rounding(totals[1]*vals["overhead"]/100))
    fee=g.entry(summary,"기술료",rounding((totals[1]+overhead)*vals["fee"]/100))
    net=g.entry(summary,"공급가액",direct+overhead+fee)
    tax=g.entry(summary,"부가가치세",net/10)
    gross=g.entry(summary,"총계",rounding(net+tax))
    cut = data["cut_unit"]
    rounded = g.entry(summary, CUTS[cut]+" 미만 절사", rounding(gross, 1-len(str(cut))))
    final = g.entry(summary,"최종 적용금액",rounded)
    g.entry(cover,"최종 적용금액",final,"원")
    require(0<final.v<=99_999_999_999_999,"적용금액 범위를 확인하세요.")
    # Preserve quantities in the existing editor. Its integer unit price
    # cannot always express the source's component-wise truncation; make that
    # difference an explicit nonnegative reconciliation row.
    legacy_rows=[]
    for r in rows:
        qty=D(r["qty"])
        if not qty:
            continue
        price=min(r["price"],int(D(r["amount"])/qty))
        amount=int(qty*price)
        legacy_rows.append(dict(item=r["item"],unit=r["unit"],qty=r["qty"],price=price,amount=amount))
        residual=r["amount"]-amount
        if residual:
            legacy_rows.append(dict(item=r["item"]+" · 원 단위 정산",unit="식",qty="1",price=residual,amount=residual))
    for label,n in (("제경비",overhead),("기술료",fee)):
        legacy_rows.append(dict(item=label,unit="식",qty="1",price=int(n.v),amount=int(n.v)))
    sub=sum(r["amount"] for r in legacy_rows)
    snapshot=dict(rows=legacy_rows,sub=sub,vat="add",tax=sub//10,
                  adjustment=int(final.v)-sub-sub//10,total=int(final.v),note="",
                  design={"schema":1,"inputs":json_value(data),"sheets":g.sheets,"total":int(final.v),
                          "formulas":[[sheet,cell,formula] for (sheet,cell),formula in g.formulas.items()],
                          "numeric_cells":[list(x) for x in sorted(g.numeric_cells)]})
    summary_costs = [*totals, direct, overhead, fee, net, tax, gross, final]
    snapshot["design"]["pages"] = pages.finish(summary_costs, data)
    return snapshot,g


def workbook(snapshot):
    """Render saved graph, retaining that revision's formulas and prices."""
    design = snapshot["design"]
    require(design.get("schema")==1 and design["total"]==snapshot["total"],"설계 원본을 확인하세요.")
    g=Graph()
    g.sheets=design["sheets"]
    g.formulas={(sheet,cell):formula for sheet,cell,formula in design["formulas"]}
    g.numeric_cells={tuple(cell) for cell in design["numeric_cells"]}
    w=Workbook()
    w.remove(w.active)
    for title,rows in g.sheets.items():
        s=w.create_sheet(title)
        for i,row in enumerate(rows,1):
            for j,value in enumerate(row,1):
                c=s.cell(i,j)
                formula=g.formulas.get((title,c.coordinate))
                if formula:
                    c.value=formula
                elif isinstance(value,(int,float)):
                    c.value=value
                elif isinstance(value,str):
                    if (title,c.coordinate) in g.numeric_cells:
                        c.value=float(D(value))
                    else:
                        c.value=value
                        c.data_type="s"
                else:
                    c.value=value
                c.alignment=Alignment(vertical="center",wrap_text=True)
                if c.data_type in ("n","f"):
                    c.number_format = '#,##0.0#####' if D(str(value)) % 1 else '#,##0'
                    if (title,c.coordinate) not in g.formulas:
                        c.font=Font(color="333333")
                if i==1:
                    c.font=Font(bold=True,color="111111")
                    c.fill=PatternFill("solid",fgColor="EEEEEE")
        for j in range(1,s.max_column+1):
            s.column_dimensions[get_column_letter(j)].width=46 if j==1 else 19
        s.freeze_panes="B2"
        s.sheet_properties.pageSetUpPr.fitToPage=True
        s.page_setup.paperSize = s.PAPERSIZE_A4
        s.page_setup.orientation="landscape"
        s.page_setup.fitToWidth=1
        s.page_setup.fitToHeight=0
        s.print_options.horizontalCentered=True
    out=BytesIO()
    w.save(out)
    return out.getvalue()
