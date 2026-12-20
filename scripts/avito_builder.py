"""Private exact-cover search over fresh catalogue rows. Goods only, review required."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import re

from avito_catalog import seller_issue
from station_compat import check_station

ROLES = ("board", "cpu", "ram", "gpu", "ssd", "psu", "cooler", "case")
KIT = {"Плата": "board", "Процессор": "cpu", "Память": "ram", "Кулер": "cooler"}
EXTRA = {
    "psu": {"Corsair HX1000": r"corsair hx1000(?![ -]?i\b)",
            "Chieftec APS-850C": r"chieftec aps[ -]?850c",
            "Chieftec Vega M 1000W": r"chieftec vega m 1000\s*(?:w|вт)",
            "Corsair RM850x": r"corsair rm850x", "Corsair RM1000x": r"corsair rm1000x",
            "DeepCool PX1000G": r"deepcool px1000g", "DeepCool PX850G": r"deepcool px850g"},
    "case": {"MSI Gungnir 100": r"msi (?:mpg )?gungnir 100",
             "Fractal Design Define 7 XL": r"fractal (?:design )?define 7 xl",
             "Phanteks Enthoo Pro 2": r"phanteks enthoo pro 2"},
    "cooler": {"Noctua NH-U14S TR4-SP3": r"noctua nh[- ]u14s tr4[- ]sp3",
               "DeepCool AK620": r"deepcool ak620(?![ -](?:digital|zero))"},
}


EXTRA_PATTERNS = {model: re.compile(r"\b" + pattern + r"\b", re.I)
                  for models in EXTRA.values() for model, pattern in models.items()}


def identify_extra(record):
    """Search lanes alone do not establish the SKU. Require a single explicit match."""
    from avito_price_audit import normalized, reason, exact_targets
    title = normalized(record.get("title") or "")
    if re.search(r"\b(?:кабель|рамка|адаптер|крепление|кронштейн|запчасти|вентилятор|крышка|стекло)\b", title,re.I):
        return record
    if not any(p.search(title) for p in EXTRA_PATTERNS.values()) or exact_targets(title):
        return record
    matches = []
    for role, models in EXTRA.items():
        for model in models:
            regex = EXTRA_PATTERNS[model]
            if regex.search(title) and reason(record, regex) == "candidate":
                matches.append((role, model))
    if len(matches) != 1:
        return record
    role, model = matches[0]
    return dict(record, category=role, target=model, matched=True)


def extract(r, now):
    if (r.get("tier") not in ("strict", "lot") or not r.get("url") or r.get("pending")
            or r.get("status") != "в выдаче" or r.get("condition") != "working"
            or r.get("attribute_conflict") or r.get("delivery_restricted")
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
        lot = r["lot"]
        if (lot.get("lot_price") != price or lot.get("warnings")
                or any(v.get("conditional") is not False or v.get("price") != price
                       or v.get("name") != "За весь комплект" for v in lot.get("variants", []))
                or lot.get("price_basis") != "lot" or lot.get("price_issue") != "resolved"):
            return
        for item in lot["parts"]:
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


def search(offers, dual=False, limit=10):
    """Reuse no listing. Keep two GPU copies, and up to eight identical individual DIMMs."""
    roles = ROLES + (("gpu2",) if dual else ())
    groups = defaultdict(list)
    for offer in offers:
        groups[tuple(sorted(offer["parts"].items()))].append(offer)
    choices = defaultdict(list)
    for key, group in groups.items():
        group.sort(key=lambda x: (x["price_rub"], x["id"]))
        base = dict(key)
        for n in range(1, 1 + min(len(group), 8 if set(base) == {"ram"} and " 1x" in base["ram"] else 1)):
            parts = dict(base)
            gb = 0
            if "ram" in parts:
                parts["ram"] = parts["ram"].replace(" 1x", f" {n}x")
                m = re.search(r"(\d+)x(\d+)GB", parts["ram"])
                if not m:
                    continue
                gb = int(m[1]) * int(m[2])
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

    def visit(parts, purchases, total, gb):
        if len(best) == limit and total >= best[-1]["total_rub"]:
            return
        if len(parts) == len(roles):
            check = check_station(dict(parts, ram=parts["ram"].split("GB")[0] + "GB"))
            if check["status"] != "incompatible":
                best.append(dict(parts=parts, purchases=purchases, total_rub=total,
                                 status=check["status"], ram_gb=gb, unknowns=check["unknowns"]))
                best.sort(key=lambda x: x["total_rub"])
                del best[limit:]
            return
        role = next(k for k in roles if k not in parts)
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
    return best, missing


def build_report(rows, now=None):
    now = now or datetime.now(timezone.utc)
    counts = Counter(str(r["id"]) for r in rows)
    offers = [o for r in rows if counts[str(r["id"])] == 1 and (o := extract(r, now))]
    one, m1 = search(offers)
    two, m2 = search(offers, True)
    active = [r for r in rows if r.get("status")=="в выдаче"]
    lots = [r["lot"] for r in active if r.get("tier")=="lot" and r.get("lot")]
    quality = dict(active=len(active), pending=sum(bool(r.get("pending")) for r in active),
                   price_conflicts=sum(bool(r.get("card_price_conflict")) for r in active),
                   lots=len(lots), resolved=sum(bool(x.get("lot_price")) for x in lots),
                   variants=sum(bool(x.get("variants")) for x in lots),
                   admitted_lots=sum(len(x["parts"])>1 for x in offers))
    return dict(tier1=one, tier2=two, missing_tier1=m1, missing_tier2=m2, quality=quality,
                eligible=len(offers), review_only=True)


def build_from_db(db):
    import sqlite3
    from avito_preliminary import build
    original = db.row_factory
    try:
        db.row_factory = sqlite3.Row
        return build_report(build(db, catalog_only=True)["rows"])
    finally:
        db.row_factory = original
