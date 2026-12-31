"""GIS design pricing, based on the supplied 2026 2-zone design workbook.

A small, fixed expression graph computes values on the server and emits the
same expressions as Excel formulas. No submitted expression is evaluated.
"""
from decimal import Decimal as D, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP, ROUND_UP
from io import BytesIO

from django.core.exceptions import ValidationError
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FACILITIES = {
    "water": ("상수도", "1.1"), "sewer": ("하수도", ".73"),
    "gas": ("가스", "1.03"), "power": ("전기", ".85"),
    "telecom": ("통신", ".85"), "heat": ("난방", "1"),
    "oil": ("송유관", "1"), "road": ("도로", ".85"),
}
PT = ("밀집시가지", "시가지", "평지", "산지", "산악지")
DB = ("밀집시가지", "시가지", "교외지", "농경지", "구릉지", "산악지")
LINES = {"exposed": "노출관로(실시간) 측량", "detect": "관로 조사/탐사", "survey": "관로 조사"}
PRICES = {
    "senior": ("고급기술자", 289265), "middle": ("중급기술자", 251596),
    "junior": ("초급기술자", 215609), "tech": ("중급기능사(측량)", 235899),
    "assistant": ("초급기능사(측량)", 200786), "cartographer": ("중급기능사(지도제작)", 242957),
    "laborer": ("보통인부", 172068), "engineer": ("정보처리기사", 249574),
    "pin": ("표시핀", 8000), "detector": ("지하매설물탐지기", 7700000),
    "software": ("입출력 S/W", 5100000), "pc": ("컴퓨터", 445454),
    "monitor": ("모니터", 153636),
    "point_check": ("공공 삼각점 심사/점", 20248),
    "line_check": ("도로 및 지하시설물도 심사/km", 182236),
    "travel": ("현장 여비/일", 37500), "stay": ("숙박/박", 70000),
    "machine": ("검측 기계비/일", 5300),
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
    result = [number(v, label, high=100) for v, label in zip(values, labels)]
    require(sum(result) == 100, "지형별 비율의 합은 100%여야 합니다.")
    return result


def default_inputs():
    return {
        "project": "", "service": "GIS DB구축 용역", "recipient": "",
        "year": 2026, "rate_source": "2026년 제공 설계내역서",
        "rates": {k: v for k, (_, v) in PRICES.items()},
        "facilities": [{"kind": "water", "exposed": "0", "detect": "0", "survey": "0",
                        "terrain": [0,100,0,0,0,0], "joint_count": 1}],
        "point_length": "0", "review_length": "0", "review_buried": "0", "review_road": "0",
        "area": "1", "spacing": "500", "point_terrain": [0,100,0,0,0],
        "map_terrain": [0,100,0,0,0,0], "overhead": "110", "fee": "20",
    }


def validate(data):
    require(isinstance(data, dict), "설계 입력을 확인하세요.")
    clean = {k: string(data.get(k), label) for k, label in
             (("project","사업명"),("service","용역명"),("recipient","수신처"),("rate_source","단가 출처"))}
    clean["year"] = int(number(data.get("year"), "단가 연도", 2000, 2100, 0))
    require(isinstance(data.get("rates"), dict) and set(data["rates"]) == set(PRICES), "단가표 전체를 입력하세요.")
    clean["rates"] = {k: int(number(data["rates"][k], label, 1, 10**10, 0)) for k,(label,_) in PRICES.items()}
    if clean["year"] != 2026 or any(clean["rates"][k] != default for k,(_,default) in PRICES.items()):
        require(clean["rate_source"] != "2026년 제공 설계내역서", "변경 단가의 실제 출처를 입력하세요.")
    facilities = data.get("facilities")
    require(isinstance(facilities, list) and 1 <= len(facilities) <= len(FACILITIES), "시설물은 1~8종 선택하세요.")
    kinds = set()
    clean["facilities"] = []
    for f in facilities:
        require(isinstance(f, dict) and isinstance(f.get("kind"), str) and f["kind"] in FACILITIES
                and f["kind"] not in kinds, "시설물 종류는 중복할 수 없습니다.")
        kinds.add(f["kind"])
        item = {"kind": f["kind"], **{k: number(f.get(k), label) for k,label in LINES.items()},
                "terrain": terrain(f.get("terrain"), DB),
                "joint_count": int(number(f.get("joint_count"), "공동구축 종류 수", 1, len(facilities), 0))}
        require(sum(item[k] for k in LINES) > 0, "시설물마다 양의 사업 연장을 입력하세요.")
        if f["kind"] == "road":
            require(not item["exposed"] and not item["detect"], "도로는 원본 기타(선형) 조사만 적용할 수 있습니다.")
        clean["facilities"].append(item)
    for key, label in (("point_length","기준점 대상 고유 연장"),("review_length","심사 대상 연장"),
                       ("review_buried","지하시설물 현지 검측 대상 연장"),("review_road","도로 현지 검측 대상 연장"),("area","도면 제작 면적"),
                       ("spacing","점간거리"),("overhead","제경비"),("fee","기술료")):
        clean[key] = number(data.get(key), label, low=1 if key=="spacing" else 0,
                            high=200 if key in ("overhead","fee") else 100000)
    total_length = sum(f[k] for f in clean["facilities"] for k in LINES)
    buried = sum(f[k] for f in clean["facilities"] if f["kind"]!="road" for k in ("survey","detect"))
    road = sum(f["survey"] for f in clean["facilities"] if f["kind"]=="road")
    require(0 < clean["point_length"] <= total_length and 0 <= clean["review_buried"] <= min(buried,clean["review_length"])
            and 0 <= clean["review_road"] <= road and clean["review_road"] + clean["review_buried"] <= clean["review_length"]
            and 0 < clean["review_length"] <= total_length, "공통 대상 연장 및 검측 연장을 확인하세요.")
    if len(facilities) == 1:
        require(clean["point_length"] == total_length and clean["review_length"] == total_length
                and clean["review_buried"] == buried and clean["review_road"] == road, "단일 시설물의 공통 연장은 사업물량과 같아야 합니다.")
    clean["point_terrain"] = terrain(data.get("point_terrain"), PT)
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
    func = {ROUND_DOWN:"TRUNC", ROUND_HALF_UP:"ROUND", ROUND_UP:"ROUNDUP"}[mode]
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
    # Quantity cells precede common quantities so a single-facility Excel
    # document derives its common lengths when the recipient edits quantities.
    facility_quantities = []
    for f in data["facilities"]:
        label, _ = FACILITIES[f["kind"]]
        g.row(inputs, label)
        lengths = {k: g.entry(inputs, title, f[k], "km") for k,title in LINES.items()}
        length = g.entry(inputs, "시설물 총연장", sum(lengths.values()), "km")
        joint = g.entry(inputs, "공동구축 종류 수", f["joint_count"], "종")
        facility_quantities.append((lengths, length, joint))

    common = {}
    if len(data["facilities"]) == 1:
        lengths, length, _ = facility_quantities[0]
        road = data["facilities"][0]["kind"] == "road"
        common = {
            "point_length": length,
            "review_length": length,
            "review_buried": 0 if road else lengths["detect"] + lengths["survey"],
            "review_road": lengths["survey"] if road else 0,
        }
    g.row(inputs, "공통 작업량", "수량", "단위")
    vals = {k:g.entry(inputs,label,common.get(k,data[k]),u) for k,label,u in (
        ("point_length","기준점 대상 고유 연장","km"),("review_length","실내 심사 대상 연장","km"),
        ("review_buried","지하시설물 현지 검측 대상 연장","km"),("review_road","도로 현지 검측 대상 연장","km"),("area","사업 면적","㎢"),("spacing","점간거리","m"),
        ("overhead","제경비","%"),("fee","기술료","%"))}
    g.row(labor,"직종","원/인"); g.row(material,"품명","원"); g.row(review,"성과심사 항목","수량 또는 금액")
    rates = {k:g.entry(labor if i<8 else material if i<13 else review,label,data["rates"][k])
             for i,(k,(label,_)) in enumerate(PRICES.items())}
    def weight(sheet, name, values, labels, factors, places):
        g.row(inputs,name,"비율 (%)")
        refs = [g.entry(inputs,label,value,"%") for label,value in zip(labels,values)]
        return g.entry(sheet,name,rounding(sum(n*D(f)/100 for n,f in zip(refs,factors)),places))

    pt = weight(points,"기준점 지형계수",data["point_terrain"],PT,("1.3","1.15","1","1.1","1.2"),3)
    map_factor = weight(db,"공통 도면 지형계수",data["map_terrain"],DB,(".71",".71",".78","1","1.06","1.16"),3)
    count = g.entry(points,"4급 기준점 수량",extreme("MAX",2,rounding(vals["point_length"]*1000/vals["spacing"],0,ROUND_HALF_UP)),"점")
    work = g.entry(points,"작업량 계수",extreme("MIN",D("1.8"),extreme("MAX",D(".9"),rounding(D(".8")+30/(count+10),3))))
    g.row(unit,"공정","직종/비목","수량","단가","금액")
    g.row(summary,"공정","단위","수량","재료 단가","노무 단가","경비 단가","재료비","노무비","경비","합계")
    rows = []
    costs = []
    def add(label,u,qty,days,mat=0,machine_days=None,machine_price=None,raw_machine=False,detect=False):
        amounts = []
        for role,duration in days.items():
            refs = g.row(unit,label,PRICES[role][0],duration,rates[role],rounding(duration*rates[role]))
            amounts.append(refs[-1])
        machine = []
        if machine_days is not None:
            for name,rate in (("상각비",machine_price*9/13900),("유지관리비",machine_price/3650)):
                if not raw_machine: rate = rounding(rate)
                amount = machine_days*rate
                if not detect: amount = rounding(amount)
                machine.append(g.row(unit,label,name,machine_days,rate,amount)[-1])
        if isinstance(mat,N):
            mat=g.row(unit,label,"재료비",1,mat,mat)[-1]
        components = [numeric(mat),numeric(sum(amounts)),numeric(sum(machine))]
        totals = [rounding(n*qty) for n in components]
        ref = g.row(summary,label,u,qty,*components,*totals,sum(totals))
        costs.append(ref[6:9])
        rows.append({"item":label,"unit":u,"qty":format(qty.v,"f"),"price":int(sum(n.v for n in components)),
                     "amount":int(sum(n.v for n in totals))})

    point_days={}
    for k,a,b in zip(("senior","middle","junior","assistant","laborer"),(10,12,14,0,0),("21.5",23,23,40,6)):
        inner=rounding(pt*work*a/150,2); outer=rounding(pt*work*D(str(b))/150,2)
        point_days[k]=g.row(points,PRICES[k][0],inner,outer,inner+outer)[-1]
    add("4급 기준점 설치·측량","점",count,point_days,mat=rates["pin"])
    computer = rates["pc"]+rates["monitor"]+rates["software"]
    crew=("middle","junior","tech","assistant")
    for f, (lengths, length, joint) in zip(data["facilities"], facility_quantities):
        label,coef = FACILITIES[f["kind"]]
        terrain_factor=weight(db,label+" 지형계수",f["terrain"],DB,("1.68","1",".78",".65",".65",".65"),2)
        coefficient=g.entry(db,label+" 시설물 계수",D(coef))
        adjusted=g.entry(db,label+" 1km 보정 연장",terrain_factor*coefficient*1000,"m")
        joint_m=g.entry(db,label+" 공동구축 위치측량 보정 연장",rounding(adjusted*(1-D(".03")*(joint-1))),"m")
        for kind,title in LINES.items():
            jobs=[("자료수집·준비",1000,(1,1,0,0),adjusted),
                  ("조사편집",511,(1,2,1,0),adjusted),("원도작성",1044,(0,2,2,0),adjusted),
                  ("대장·속성 DB",600,(1,2,1,0),adjusted)]
            if kind=="detect": jobs.append(("매설 위치측량",458,(1,2,1,3),joint_m))
            if kind=="exposed": jobs.append(("노출 위치측량",86,(1,1,0,0),joint_m))
            by_role={k:[] for k in crew}
            for job,speed,team,m in jobs:
                refs=g.row(db,label+" "+title+" / "+job,*[rounding(m*n/speed,2) for n in team])
                for k,ref in zip(crew,refs[1:]): by_role[k].append(ref)
            days={k:sum(v) for k,v in by_role.items()}
            days["senior"]=rounding(sum(days.values())/10,2)
            add(label+" "+("선형 조사" if f["kind"]=="road" and kind=="survey" else title),"km",lengths[kind],days,
                machine_days=rounding(adjusted/458,2) if kind=="detect" else None,
                machine_price=rates["detector"],detect=kind=="detect")
        edit=adjusted/800
        add(label+" 정위치편집","km",length,{"senior":rounding(edit/10,2),"engineer":rounding(edit/10,2),
            "cartographer":rounding(edit,2)},machine_days=rounding(edit,2),machine_price=computer)
        structure=rounding(adjusted/1120,2)
        add(label+" 구조화편집","km",length,{"senior":rounding(structure/10,2),"engineer":rounding(structure*D(".6"),2),
            "cartographer":rounding(structure*D(".3"),2)},machine_days=structure,machine_price=computer)
    drawing=map_factor/D(".1528")
    add("도로 및 지하시설물도 제작편집","㎢",vals["area"],{"senior":drawing/5,"junior":drawing/4,
        "engineer":drawing/20,"cartographer":drawing/2},machine_days=drawing,machine_price=computer,raw_machine=True)
    totals=[g.entry(summary,label,sum(c[i] for c in costs)) for i,label in enumerate(("재료비 소계","노무비 소계","경비 소계"))]
    direct=g.entry(summary,"직접비 소계",sum(totals))
    overhead=g.entry(summary,"제경비",rounding(totals[1]*vals["overhead"]/100))
    fee=g.entry(summary,"기술료",rounding((totals[1]+overhead)*vals["fee"]/100))
    net=g.entry(summary,"공급가액",direct+overhead+fee)
    tax=g.entry(summary,"부가가치세",net/10)
    gross=g.entry(summary,"총계",rounding(net+tax))
    rounded=g.entry(summary,"천 원 단위 절사",rounding(gross,-3))
    length=vals["review_length"]; buried=vals["review_buried"]
    qty=choose(length,"<",1,length,rounding(length/5,0,ROUND_UP))
    indoor=g.entry(review,"실내심사비",rounding(count/2,0,ROUND_UP)*rates["point_check"]+rounding(qty*rates["line_check"]))
    sample=g.entry(review,"현지검측 심사량",rounding(buried/50,3,ROUND_UP),"km")
    road_sample=g.entry(review,"도로 현지검측 심사량",rounding(vals["review_road"]/50,3,ROUND_UP),"km")
    field=[]; travel=[]
    for role,factor,road_factor in zip(("senior","middle","junior","tech","assistant"),("1.25","2.57","4.64","2.07","3.28"),(".49","1.48","2.46",".98","0")):
        eligible=choose(buried,"<",10,0,buried) if role=="assistant" else buried
        applied=choose(sample,"<",10,0,sample) if role=="assistant" else sample
        road_days=road_sample*D(road_factor)
        applicable=eligible + (vals["review_road"] if role!="assistant" else 0)
        days=g.entry(review,PRICES[role][0]+" 검측 일수",choose(applicable,">",0,extreme("MAX",1,applied*D(factor)+road_days),0))
        field.append(choose(applicable,">",0,extreme("MAX",rates[role],rounding(applied*D(factor)*rates[role])+rounding(road_days*rates[role])),0))
        cnt=rounding(days,0,ROUND_HALF_UP)
        travel.append(cnt*rates["travel"]+extreme("MAX",0,cnt-1)*rates["stay"])
    onsite=g.entry(review,"현장심사비",sum(field))
    review_overhead=g.entry(review,"제경비",rounding((indoor+onsite)*D("1.1")))
    review_fee=g.entry(review,"기술료",rounding((indoor+onsite+review_overhead)*D(".13")))
    travel_cost=g.entry(review,"현장 여비",sum(travel))
    equipment=g.entry(review,"기계비",rounding(rounding(sample*D(".76"),3,ROUND_HALF_UP)*rates["machine"]))
    review_net=g.entry(review,"성과심사 공급가액",rounding(indoor+onsite+review_overhead+review_fee+travel_cost+equipment,-1))
    review_tax=g.entry(review,"성과심사 부가세",rounding(review_net/10,-1))
    review_total=g.entry(review,"성과심사비",review_net+review_tax)
    g.entry(summary,"성과심사비",review_total)
    final=g.entry(summary,"최종 적용금액",rounding(rounded+review_total,-5))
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
    for label,n in (("제경비",overhead),("기술료",fee),("성과심사 공급가액",review_net)):
        legacy_rows.append(dict(item=label,unit="식",qty="1",price=int(n.v),amount=int(n.v)))
    sub=sum(r["amount"] for r in legacy_rows)
    snapshot=dict(rows=legacy_rows,sub=sub,vat="add",tax=sub//10,
                  adjustment=int(final.v)-sub-sub//10,total=int(final.v),note="",
                  design={"schema":1,"inputs":json_value(data),"sheets":g.sheets,"total":int(final.v),
                          "formulas":[[sheet,cell,formula] for (sheet,cell),formula in g.formulas.items()],
                          "numeric_cells":[list(x) for x in sorted(g.numeric_cells)]})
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
                    c.number_format='#,##0.###'
                    if (title,c.coordinate) not in g.formulas:
                        c.font=Font(color="176C75")
                if i==1:
                    c.font=Font(bold=True,color="FFFFFF")
                    c.fill=PatternFill("solid",fgColor="176C75")
        for j in range(1,s.max_column+1):
            s.column_dimensions[get_column_letter(j)].width=46 if j==1 else 19
        s.freeze_panes="B2"
        s.sheet_properties.pageSetUpPr.fitToPage=True
        s.page_setup.orientation="landscape"
        s.page_setup.fitToWidth=1
        s.page_setup.fitToHeight=0
        s.print_options.horizontalCentered=True
    out=BytesIO()
    w.save(out)
    return out.getvalue()
