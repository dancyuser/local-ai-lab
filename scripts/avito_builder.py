"""Private exact-cover search over fresh catalogue rows. Goods only, review required."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import re

from avito_catalog import seller_issue
from avito_price_audit import avito_link
from station_compat import check_station

ROLES = ("board", "cpu", "ram", "gpu", "ssd", "psu", "cooler", "case")
KIT = {"Плата": "board", "Процессор": "cpu", "Память": "ram", "Кулер": "cooler"}
EXTRA = {
    "psu": {"Corsair HX1000": r"corsair hx1000(?![ -]?i\b)",
            "Chieftec APS-850C": r"chieftec aps[ -]?850c",
            "Chieftec Vega M 1000W": r"chieftec vega m 1000\s*(?:w|вт)",
            "Corsair RM850x": r"corsair rm850x", "Corsair RM1000x": r"corsair rm1000x",
            "DeepCool PX1000G": r"deepcool px1000g", "DeepCool PX850G": r"deepcool px850g",
            "DeepCool PQ1000G": r"deepcool (?:gamerstorm )?pq1000g",
            "DeepCool DQ850-M-V2L": r"deepcool dq850-m-v2l",
            "Corsair HX1200": r"corsair hx1200(?![ -]?i\b)",
            "Montech Titan Gold 1000W": r"montech titan gold 1000\s*(?:w|вт)"},
    "case": {"MSI Gungnir 100": r"msi (?:mpg )?gungnir 100",
             "Fractal Design Define 7 XL": r"fractal (?:design )?define 7 xl",
             "Phanteks Enthoo Pro 2": r"phanteks enthoo pro 2",
             "Phanteks Enthoo Evolv X": r"phanteks enthoo evolv x",
             "DeepCool CK560": r"deepcool ck560", "DeepCool CK500": r"deepcool ck500",
             "Lian Li Lancool 215": r"lian li lancool 215",
             "Lian Li O11 Dynamic EVO XL": r"lian li o11 dynamic evo xl",
             "Montech Air 903 Max": r"montech air 903 max"},
    "cooler": {"Noctua NH-U14S TR4-SP3": r"noctua nh[- ]u14s tr4[- ]sp3",
               "DeepCool AK620": r"deepcool ak620(?![ -](?:digital|zero))",
               "DeepCool Redhat": r"deepcool red ?hat",
               "be quiet! Dark Rock 4": r"be quiet!? dark rock 4",
               "Thermalright Silver Soul 110": r"thermalright silver soul 110"},
}


EXTRA_PATTERNS = {model: re.compile(r"\b" + pattern + r"\b", re.I)
                  for models in EXTRA.values() for model, pattern in models.items()}


def identify_extra(record):
    """Search lanes alone do not establish the SKU. Require a single explicit match."""
    from avito_price_audit import normalized, reason, exact_targets
    title = normalized(record.get("title") or "")
    if re.search(r"\b(?:кабел\w*|рамка|адаптер|креплен\w*|кронштейн|запчасти|вентилятор\w*|крышка|стекло|"
                 r"для|панел\w*|стойк\w*|коробка|переходник|шлейф|кожух|клипс\w*|backplate|"
                 r"mounting|bracket|cable|kit|pc|пк|системный блок|ryzen|core i\d|rtx|radeon)\b", title,re.I):
        return record
    if not any(p.search(title) for p in EXTRA_PATTERNS.values()) or exact_targets(title):
        return record
    matches = []
    for role, models in EXTRA.items():
        for model in models:
            regex = EXTRA_PATTERNS[model]
            if regex.search(title):
                matches.append((role, model))
    if len(matches) != 1:
        return record
    role, model = matches[0]
    if reason(record, EXTRA_PATTERNS[model]) != "candidate":
        return record
    return dict(record, category=role, target=model, matched=True)


def extract(r, now):
    if (r.get("tier") not in ("strict", "lot") or not avito_link(r.get("url")) or r.get("pending")
            or r.get("status") != "в выдаче" or r.get("condition") != "working"
            or r.get("attribute_conflict") or r.get("card_price_conflict") or r.get("delivery_restricted")
            or r.get("region") not in ("rf", "spb") or seller_issue(r)):
        return
    try:
        for key in ("detail_at", "last_seen"):
            if not now - timedelta(days=1) <= datetime.fromisoformat(r.get(key)) <= now:
                return
    except (TypeError, ValueError):
        return
    price = r["price"]
    if type(price) is not int or not 0 < price <= 150000:
        return
    parts = {}
    if r["tier"] == "lot":
        lot = r.get("lot") or {}
        if (lot.get("lot_price") != price or lot.get("warnings")
                or any(v.get("conditional") is not False or v.get("price") != price
                       or v.get("name") != "За весь комплект" for v in lot.get("variants", []))
                or lot.get("price_basis") != "lot" or lot.get("price_issue") != "resolved"):
            return
        for item in lot.get("parts", []):
            role = KIT.get(item["name"])
            model = item.get("model")
            n = item.get("quantity")
            if not role or role in parts or not model:
                return
            if role == "ram":
                m = re.fullmatch(r"DDR4 (L?RDIMM) (16|32|64) ГБ за модуль", model, re.I)
                if not m or type(n) is not int or not 1 <= n <= 8:
                    return
                model = f"DDR4 {m[1]} {n}x{m[2]}GB"
            elif n not in (None, 1):
                return
            parts[role] = model
    else:
        role, model = r["category"], r["target"]
        if role == "cooling":
            role = "cooler"
        if role not in ROLES or not model:
            return
        if role == "ram":
            m = re.fullmatch(r"(l?rdimm)-(16|32|64)-(\d+)", model)
            if not m:
                return
            model = f"DDR4 {m[1].upper()} 1x{m[2]}GB {m[3]}"
        elif role == "gpu":
            model = {"3090-24": "RTX 3090", "3060-12": "RTX 3060 12GB"}.get(model, model)
        elif role == "cpu":
            model = re.sub(r"^(e5-\d+)v", r"\1 v", model).upper().replace("V", "v")
        elif role == "board":
            model = model.upper()
        parts[role] = model
    if parts:
        return dict(id=str(r["id"]), parts=parts, price_rub=price)


def search(offers, dual=False, limit=10, *, cover_gpu_models=False):
    """Reuse no listing. Combine only identical standalone memory packs, up to eight DIMMs."""
    roles = ROLES + (("gpu2",) if dual else ())
    groups = defaultdict(list)
    for offer in offers:
        groups[tuple(sorted(offer["parts"].items()))].append(offer)
    choices = defaultdict(list)
    for key, group in groups.items():
        group.sort(key=lambda x: (x["price_rub"], x["id"]))
        base = dict(key)
        pack = re.fullmatch(r"(DDR4 L?RDIMM )(\d+)x(\d+)GB( \d+)?", base.get("ram", ""), re.I)
        if "ram" in base and (not pack or not int(pack[2]) or not int(pack[3])):
            continue
        count = min(len(group), 8 // int(pack[2])) if set(base) == {"ram"} else 1
        for n in range(1, count + 1):
            parts = dict(base)
            gb = 0
            if "ram" in parts:
                dimms = n * int(pack[2])
                parts["ram"] = f"{pack[1]}{dimms}x{pack[3]}GB{pack[4] or ''}"
                gb = dimms * int(pack[3])
                if gb < (128 if dual else 64) or dual and gb > 256:
                    continue
            for role in parts:
                choices[role].append((parts, group[:n], gb))
            if dual and set(parts) == {"gpu"} and len(group) > 1:
                choices["gpu2"].append(({"gpu2": parts["gpu"]}, group[1:2], 0))
    if dual and len(choices["gpu"]) > 1:
        for parts, items, gb in choices["gpu"]:
            choices["gpu2"].append(({"gpu2": parts["gpu"]}, items, gb))
    missing = [role for role in roles if not choices[role]]
    best = []
    cheapest = {}
    gpu_roles = ("gpu", "gpu2") if dual else ("gpu",)
    order = gpu_roles + tuple(k for k in roles if k not in gpu_roles) if cover_gpu_models else roles

    def layout(parts):
        return tuple(parts.get(k) for k in gpu_roles)

    def visit(parts, purchases, total, gb):
        if len(best) == limit and total >= best[-1]["total_rub"]:
            # A pricier GPU configuration may still improve the capacity frontier.
            other = cheapest.get(layout(parts))
            if not cover_gpu_models or other and total >= other["total_rub"]:
                return
        if len(parts) == len(roles):
            check = check_station(parts)
            if check["status"] != "incompatible":
                row = dict(parts=parts, purchases=purchases, total_rub=total,
                           status=check["status"], ram_gb=gb, unknowns=check["unknowns"])
                key = layout(parts)
                if cover_gpu_models and (key not in cheapest or total < cheapest[key]["total_rub"]):
                    cheapest[key] = row
                best.append(row)
                best.sort(key=lambda x: x["total_rub"])
                del best[limit:]
            return
        role = next(k for k in order if k not in parts)
        used = {x["id"] for x in purchases}
        for new, items, size in choices[role]:
            if new.keys() & parts.keys() or any(i["id"] in used for i in items):
                continue
            if role == "gpu2" and new["gpu2"] < parts["gpu"]:
                continue
            buys = [dict(id=i["id"], price_rub=i["price_rub"], roles=sorted(new)) for i in items]
            visit({**parts, **new}, purchases + buys, total + sum(i["price_rub"] for i in items), gb or size)
    if not missing:
        visit({}, [], 0, 0)
    if cover_gpu_models:
        included = {layout(row["parts"]) for row in best}
        best.extend(sorted((row for k,row in cheapest.items() if k not in included),
                           key=lambda row: row["total_rub"]))
    return best, missing


def build_report(rows, now=None, *, include_offers=False):
    now = now or datetime.now(timezone.utc)
    counts = Counter(str(r["id"]) for r in rows)
    offers = [o for r in rows if counts[str(r["id"])] == 1 and (o := extract(r, now))]
    one, m1 = search(offers, cover_gpu_models=include_offers)
    two, m2 = search(offers, True, cover_gpu_models=include_offers)
    active = [r for r in rows if r.get("status")=="в выдаче"]
    lots = [r["lot"] for r in active if r.get("tier")=="lot" and r.get("lot")]
    quality = dict(active=len(active), pending=sum(bool(r.get("pending")) for r in active),
                   price_conflicts=sum(bool(r.get("card_price_conflict")) for r in active),
                   lots=len(lots), resolved=sum(bool(x.get("lot_price")) for x in lots),
                   variants=sum(bool(x.get("variants")) for x in lots),
                   admitted_lots=sum(len(x["parts"])>1 for x in offers))
    coverage = {}
    for role in ROLES:
        matching = [r for r in active if r.get("category") == role
                    or role == "cooler" and r.get("category") == "cooling"
                    or any(KIT.get(i.get("name")) == role for i in (r.get("lot") or {}).get("parts", []))]
        coverage[role] = dict(active=len(matching), reread=sum(r.get("tier") == "reread" for r in matching),
                              admitted=sum(role in o["parts"] for o in offers))
    result = dict(tier1=one, tier2=two, missing_tier1=m1, missing_tier2=m2, quality=quality,
                  coverage=coverage, eligible=len(offers), review_only=True)
    if include_offers:
        result["offers"] = offers
    return result


def build_from_db(db, now=None, *, include_offers=False):
    import sqlite3
    from avito_preliminary import build
    original = db.row_factory
    try:
        db.row_factory = sqlite3.Row
        now = datetime.fromisoformat(now) if isinstance(now, str) else now or datetime.now(timezone.utc)
        rows = build(db, catalog_only=True, now=now.isoformat())["rows"]
        return build_report(rows, now, include_offers=include_offers)
    finally:
        db.row_factory = original
