"""GIS design workbook, 2구역. Nonnegative decimal arithmetic, truncating at sheet boundaries."""

from decimal import Decimal as D, ROUND_HALF_UP, ROUND_UP

# Prices in the supplied 2026 workbook. New price sets never modify these defaults.
PRICES = {
    "senior": ("고급기술자", 289265),
    "middle": ("중급기술자", 251596),
    "junior": ("초급기술자", 215609),
    "tech": ("중급기능사 · 측량", 235899),
    "assistant": ("초급기능사 · 측량", 200786),
    "cartographer": ("중급기능사 · 지도제작", 242957),
    "laborer": ("보통인부", 172068),
    "engineer": ("정보처리기사", 249574),
    "pin": ("표시핀", 8000),
    "detector": ("지하매설물탐지기", 7700000),
    "software": ("입출력 소프트웨어", 5100000),
    "pc": ("컴퓨터", 445454),
    "monitor": ("모니터", 153636),
    "point_check": ("삼각점 심사 / 점", 20248),
    "line_check": ("시설물도 심사 / km", 182236),
    "travel": ("현장 여비 / 일", 37500),
    "stay": ("숙박 / 박", 70000),
    "machine": ("검측 기계비 / 일", 5300),
}
FACILITIES = {
    "water": ("상수도", "1.1"),
    "sewer": ("하수도", ".73"),
    "gas": ("가스", "1.03"),
    "power": ("전기", ".85"),
    "telecom": ("통신", ".85"),
    "heat": ("난방", "1"),
    "oil": ("송유관", "1"),
    "road": ("도로", ".85"),
}
POINT_TERRAIN = ("밀집시가지", "시가지", "평지", "산지", "산악지")
DB_TERRAIN = ("밀집시가지", "시가지", "교외지", "농경지", "구릉지", "산악지")
LINES = {
    "exposed": "노출관로(실시간) 측량",
    "survey": "관로 조사",
    "detect": "관로 조사/탐사",
}
ITEMS = {
    "points": ("4급 기준점측량", "점"),
    **{k: (v, "km") for k, v in LINES.items()},
    "position": ("정위치편집", "km"),
    "structure": ("구조화편집", "km"),
    "map": ("지하시설물도 제작편집", "㎢"),
    "review": ("공공측량 성과심사", "식"),
}
CREW = ("senior", "middle", "junior", "tech", "assistant")


def cut(value, places=2):
    scale = 10**places
    return D(int(value * scale)) / scale


def weighted(data, prefix, factors, places):
    return cut(
        sum(data[f"{prefix}{i}"] * D(f) for i, f in enumerate(factors)) / 100, places
    )


def line_days(metres, kind):
    # DB_대가산출근거 36:42. Each operation is truncated before summing by role.
    jobs = [
        ("자료수집·준비", 1000, (1, 1, 0, 0), metres),
        ("조사편집", 511, (1, 2, 1, 0), metres),
        ("원도작성", 1044, (0, 2, 2, 0), metres),
        ("대장·속성 DB", 600, (1, 2, 1, 0), metres),
    ]
    if kind == "detect":
        jobs.append(("매설 위치측량", 458, (1, 2, 1, 3), int(metres)))
    elif kind == "exposed":
        jobs.append(("노출 위치측량", 86, (1, 1, 0, 0), int(metres)))
    steps = [
        (label, length, speed, [cut(length * D(n) / speed) for n in team])
        for label, speed, team, length in jobs
    ]
    days = [sum(step[3][i] for step in steps) for i in range(4)]
    return dict(zip(CREW, [cut(sum(days) / 10), *days])), steps


def inspection(points, length, buried, rates):
    checks = length if length < 1 else (length / 5).to_integral_value(rounding=ROUND_UP)
    indoor = ((points + 1) // 2) * rates["point_check"] + int(
        checks * rates["line_check"]
    )
    field = travel = 0
    sample = (buried / 50).quantize(D(".001"), rounding=ROUND_UP)
    if buried:
        for role, factor in zip(CREW, ("1.25", "2.57", "4.64", "2.07", "3.28")):
            if role == "assistant" and buried < 10:
                continue
            # M11 and N11 in the workbook have distinct thresholds.
            days = max(
                D(1), (0 if role == "assistant" and sample < 10 else sample) * D(factor)
            )
            field += int(days * rates[role])
            count = int(days.to_integral_value(rounding=ROUND_HALF_UP))
            travel += count * rates["travel"] + (count - 1) * rates["stay"]
    equipment = int(
        (sample * D(".76")).quantize(D(".001"), rounding=ROUND_HALF_UP)
        * rates["machine"]
    )
    overhead = (indoor + field) * 110 // 100
    fee = (indoor + field + overhead) * 13 // 100
    net = (indoor + field + overhead + fee + travel + equipment) // 10 * 10
    tax = net // 100 * 10
    return {
        "rows": list(
            zip(
                (
                    "실내심사",
                    "현장심사",
                    "제경비",
                    "기술료",
                    "현장 여비",
                    "기계비",
                    "공급가액 · 10원 단위",
                    "부가세",
                ),
                (indoor, field, overhead, fee, travel, equipment, net, tax),
            )
        ),
        "amount": net + tax,
    }


def design(data, rates):
    km = sum(data[k] for k in LINES)
    points = max(
        2, int((km * 1000 / data["spacing"]).to_integral_value(rounding=ROUND_HALF_UP))
    )
    terrain = weighted(data, "pt", ("1.3", "1.15", "1", "1.1", "1.2"), 3)
    work = min(D("1.8"), max(D(".9"), cut(D(".8") + D(30) / (points + 10), 3)))
    factor = weighted(data, "db", ("1.68", "1", ".78", ".65", ".65", ".65"), 2)
    map_factor = weighted(data, "db", (".71", ".71", ".78", "1", "1.06", "1.16"), 3)
    facility, coefficient = FACILITIES[data["facility"]]
    adjusted = factor * D(coefficient)
    rows = []

    def add(key, qty, days, *, material=0, machine_days=0, price=0):
        labor = [
            (PRICES[k][0], d, rates[k], int(d * rates[k])) for k, d in days.items()
        ]
        machines = []
        if price:
            depreciation = D(price) * 9 / 13900
            maintenance = D(price) / 3650
            for label, rate in (("상각비", depreciation), ("유지관리비", maintenance)):
                if key != "map":
                    rate = int(rate)
                amount = machine_days * rate
                machines.append(
                    (
                        label,
                        machine_days,
                        rate,
                        amount if key == "detect" else int(amount),
                    )
                )
        costs = (material, sum(r[3] for r in labor), sum(r[3] for r in machines))
        amounts = [int(n * qty) for n in costs]
        label, unit = ITEMS[key]
        if key in LINES or key in ("position", "structure"):
            label = f"{facility} {label}"
        rows.append(
            dict(
                key=key,
                label=label,
                unit=unit,
                qty=qty,
                labor=labor,
                machines=machines,
                costs=costs,
                price=sum(costs),
                amounts=amounts,
                total=sum(amounts),
            )
        )

    # 기준점_산출근거 E52:S56, distance factor fixed at 1 in the source.
    point_days = {
        k: cut(D(a) * terrain * work / 150) + cut(D(b) * terrain * work / 150)
        for k, a, b in zip(
            ("senior", "middle", "junior", "assistant", "laborer"),
            (10, 12, 14, 0, 0),
            ("21.5", 23, 23, 40, 6),
        )
    }
    add("points", points, point_days, material=rates["pin"])
    rows[-1][
        "basis"
    ] = f"점간격 {data['spacing']} m · 내업과 외업 각각 표준 인원 × {terrain} × {work} ÷ 150, 소수 둘째 자리까지 절사 후 합산"
    for key in LINES:
        if data[key]:
            labor, steps = line_days(adjusted * 1000, key)
            add(
                key,
                data[key],
                labor,
                machine_days=cut(adjusted * 1000 / 458),
                price=rates["detector"] if key == "detect" else 0,
            )
            rows[-1].update(
                steps=steps,
                basis="직종별 인원 × 보정 연장 ÷ 일 작업량. 고급기술자는 나머지 직종 합계의 10% 적용",
            )
    computer = rates["pc"] + rates["monitor"] + rates["software"]
    edit = adjusted / D(".8")
    add(
        "position",
        km,
        dict(senior=cut(edit / 10), engineer=cut(edit / 10), cartographer=cut(edit)),
        machine_days=cut(edit),
        price=computer,
    )
    rows[-1][
        "basis"
    ] = f"시설물 계수 × 지형계수 ÷ (0.1 km/h × 8시간) = {cut(edit)}일 · 작업관리 각 10%"
    structure = cut(adjusted / D("1.12"))
    add(
        "structure",
        km,
        dict(
            senior=cut(structure / 10),
            engineer=cut(structure * 6 / 10),
            cartographer=cut(structure * 3 / 10),
        ),
        machine_days=structure,
        price=computer,
    )
    rows[-1][
        "basis"
    ] = f"시설물 계수 × 지형계수 ÷ (0.14 km/h × 8시간) = {structure}일 · 직종별 10%, 60%, 30% 적용"
    drawing = map_factor / D(".1528")
    add(
        "map",
        data["area"],
        dict(
            senior=drawing / 5,
            junior=drawing / 4,
            engineer=drawing / 20,
            cartographer=drawing / 2,
        ),
        machine_days=drawing,
        price=computer,
    )
    rows[-1][
        "basis"
    ] = f"도면 지형계수 {map_factor} ÷ (0.0191 ㎢/h × 8시간) · 직종별 20%, 25%, 5%, 50% 적용"
    totals = [sum(r["amounts"][i] for r in rows) for i in range(3)]
    overhead = int(totals[1] * data["overhead"] / 100)
    fee = int((totals[1] + overhead) * data["fee"] / 100)
    net = sum(totals) + overhead + fee
    vat = D(net) / 10
    gross = int(net + vat)
    rounded = gross // 1000 * 1000
    review = inspection(points, km, km - data["exposed"], rates)
    final = (rounded + review["amount"]) // 100000 * 100000
    summary = list(
        zip(
            (
                "직접비 소계",
                "제경비",
                "기술료",
                "공급가액",
                "부가세",
                "총계",
                "천 원 단위 절사",
                "성과심사비",
            ),
            (sum(totals), overhead, fee, net, vat, gross, rounded, review["amount"]),
        )
    )
    basis = [
        ("총연장 (km)", km),
        ("4급 기준점 (점)", points),
        ("기준점 지형계수", terrain),
        ("작업량 계수", work),
        ("시설물 계수", coefficient),
        ("관로 지형계수", factor),
        ("1km당 보정 연장 (m)", adjusted * 1000),
        ("도면 지형계수", map_factor),
    ]
    return dict(
        rows=rows,
        totals=totals,
        summary=summary,
        review=review,
        amount=final,
        basis=basis,
    )


def calculate(data, rates):
    result = design(data, rates) if data["mode"] == "design" else None
    if result:
        qty = {r["key"]: r["qty"] for r in result["rows"]}
        qty["review"] = 1
    else:
        qty = {k: data["qty_" + k] for k in ITEMS}
    quote = []
    for key, (label, unit) in ITEMS.items():
        count = qty.get(key)
        if not count:
            continue
        price = data["price_" + key]
        if key == "map" and not result:
            unit = "식"
        if key in LINES or key in ("position", "structure"):
            label = FACILITIES[data["facility"]][0] + " " + label
        quote.append(
            dict(
                key=key,
                label=label,
                qty=count,
                unit=unit,
                price=price,
                amount=int(count * price) if price is not None else None,
            )
        )
    complete = bool(quote) and all(row["amount"] is not None for row in quote)
    total = sum(r["amount"] for r in quote) // 10000 * 10000 if complete else None
    return dict(design=result, quote=quote, complete=complete, amount=total)
