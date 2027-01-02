"""Printable tables captured together with the priced revision."""
from decimal import Decimal


def fmt(value):
    if hasattr(value, 'v'):
        value = value.v
    if isinstance(value, (Decimal, int)):
        return format(value, ',.6f').rstrip('0').rstrip('.')
    return str(value)


def table(header, rows):
    return {"header": header.split("|"), "rows": [[fmt(v) for v in row] for row in rows]}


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
                basis, material, machine_days, machine_price, detect, raw_machine):
        index = len(self.units) + 1
        ref = f"제 {index}호"
        self.summary.append([label, qty, unit, *[x for pair in zip(components, totals) for x in pair],
                             sum(components), sum(totals), ref])
        body = []
        for role, amount in zip(days, details):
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
        title = f"{ref}　{label}　·　1{unit}당"
        self.units.append(dict(section="일위대가", title="일위대가표", subtitle=title,
                               grid=table("", body)["rows"]))
        self.bases.append(dict(section="basis", title="대가 산출근거", subtitle=title, blocks=basis))

    def finish(self, costs, data):
        pages = []
        for start in range(0, len(self.summary), 12):
            grid = self.summary[start:start+12]
            pages.append(dict(section="총괄내역서", title="총괄내역서", grid=table("", grid)["rows"]))
        pages[-1]["costs"] = [[label, fmt(n)] for label, n in costs]
        pages.extend(self.units)
        pages.extend(self.bases)
        for section, title, use in (("labor", "적용 노임단가", self.roles),
                                    ("material", "재료비 및 기계경비", self.materials)):
            rows = [(self.names[key], self.rates[key], ", ".join(ids)) for key, ids in use.items()]
            blocks = [table("직종|노임 (원/인)|적용 일위대가 번호" if section == "labor" else
                            "품목|적용 가격 (원)|적용 일위대가 번호", rows)]
            pages.append(dict(section=section, title=title,
                              subtitle=f'{data["year"]}년 · {data["rate_source"]}', blocks=blocks))
        for start in range(0, len(self.equipment), 10):
            if start:
                blocks = []
                pages.append(dict(section="material", title="기계경비 계속", blocks=blocks))
            blocks.append("기계경비 = 사용 일수 × 일 상각비 + 사용 일수 × 일 유지관리비")
            blocks.append(table("공정|장비|구입가|일수|일 상각비|일 유지관리비|경비 합계",
                                self.equipment[start:start+10]))
        return pages
