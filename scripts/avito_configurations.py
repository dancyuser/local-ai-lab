"""Private, review-only matching of confirmed local listings to optimizer BOMs."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from itertools import combinations_with_replacement
import json

from avito_price_audit import avito_link
import bom_optimizer as bom
from hardware_compatibility import evaluate

LIMITS = (100000, 150000)


def band(low, high, limit):
    if low > limit:
        return "over"
    if high is None:
        return "unknown"
    return "within" if high <= limit else "crosses"


def timepoint(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("timezone missing")
    return t


def quote(source, review, now, allowed):
    if not review:
        return "needs_review"
    try:
        if source["region"]=="rf" and source.get("delivery_refused"):
            return "delivery"
        if source["decision"] in ("delivery_refused","attribute_conflict","inactive", "missing_detail", "missing_source_or_price",
                                  "stale_detail", "conflicting_prices", "condition_unconfirmed"):
            return "unconfirmed"
        if source["decision"] != "candidate" and review.get("manual_override") is not True:
            return "verify_lot"
        if not avito_link(source["url"]) or not all(review.get(k) is True for k in
                ("available", "working", "exact_model", "budget_eligible")):
            return "unconfirmed"
        if not 4.7 <= float(str(source["rating"]).replace(",", ".")) <= 5:
            return "rating"
        if source["region"] != "spb" and (source["region"] != "rf" or source["delivery"] is not True):
            return "delivery"
        if any(review[k] != source[k] for k in ("detail_at", "last_price", "url", "title")):
            return "changed"
        detail = timepoint(source["detail_at"])
        seen = timepoint(source["last_seen"])
        if min(detail, seen) < now - timedelta(days=1) or max(detail, seen) > now:
            return "stale"
        if source.get("price_changed_at") and timepoint(source["price_changed_at"]) > detail:
            return "changed"
        qty = review["quantity"]
        price = source["last_price"]
        parts = review["parts"]
        if not (bom.positive_int(price) and price <= 150000 and bom.positive_int(qty)
                and isinstance(parts, dict) and parts and set(parts) <= allowed
                and all(bom.positive_int(n) for n in parts.values())):
            return "invalid_parts"
        if review["basis"] == "unit" and sum(parts.values()) == qty:
            price *= qty
        elif review["basis"] != "lot" or qty != 1:
            return "basis"
        shipping = review.get("shipping")
        if shipping is not None and (type(shipping) is not int or shipping < 0):
            return "shipping"
        return dict(id=source["id"], url=source["url"], title=source["title"],
                    detail_at=source["detail_at"], last_seen=source["last_seen"],
                    parts=parts, goods=price, delivered=None if shipping is None else price+shipping)
    except (KeyError, ValueError, TypeError, OverflowError):
        return "invalid_review"


def baskets(wanted, offers):
    """Exact cover, each listing usable once. Keep cheapest known and unknown per state."""
    keys = sorted(wanted)
    goal = tuple(wanted[k] for k in keys)
    states = {((0,)*len(keys), True): (0, [])}
    for item in offers:
        if not item["parts"].keys() <= wanted.keys():
            continue
        for (used, known), (cost, selected) in list(states.items()):
            filled = tuple(n + item["parts"].get(k, 0) for k, n in zip(keys, used))
            if any(n > target for n, target in zip(filled, goal)):
                continue
            key = filled, known and item["delivered"] is not None
            total = cost + (item["delivered"] or item["goods"])
            if key not in states or total < states[key][0]:
                states[key] = total, selected+[item]
    for (filled, known), (cost, selected) in states.items():
        if filled == goal:
            yield known, cost, selected


def build(snapshot, review, now=None):
    now = now or datetime.now(timezone.utc)
    data = bom.read(bom.INPUT)
    hw = {x["id"]: x for x in bom.read("hardware/registry.json")}
    compat = bom.read("compatibility/boards-2026-12-14.json")
    gpus = {g["hardware_id"]: g for g in data["gpus"] if hw[g["hardware_id"]]["vram_gib"] >= 12}
    platforms = [p for p in data["platforms"] if p["sockets"] == 1 and p["ram_gib"] >= 64]
    storage = [s for s in data["storage"] if s["capacity_tb"] >= 1]
    allowed = set(gpus) | {s["id"] for s in storage}
    for p in platforms:
        allowed.update([p["board"], p["cpu"], "ram:"+p["id"]])
    latest = {}
    conflicts = set()
    for group in snapshot["groups"]:
        for item in group["sources"]:
            entry = dict(item, region=group["region"])
            lid = str(entry["id"])
            try:
                t = timepoint(entry["last_seen"])
            except (TypeError, ValueError, KeyError):
                t = datetime.max.replace(tzinfo=timezone.utc)
            if lid not in latest or t > latest[lid][0]:
                latest[lid] = t, entry
                conflicts.discard(lid)
            elif t == latest[lid][0] and entry != latest[lid][1]:
                conflicts.add(lid)
    offers, pending, rows = [], [], []
    for lid, (_, entry) in latest.items():
        result = "conflict" if lid in conflicts else quote(entry, review.get("offers", {}).get(lid), now, allowed)
        if isinstance(result, str):
            pending.append(dict(id=lid, reason=result, decision=entry.get("decision")))
        else:
            offers.append(result)
    available = {key for item in offers for key in item["parts"]}
    for p in platforms:
        base = Counter({p["board"]: 1, p["cpu"]: 1, "ram:"+p["id"]: p["dimm_count"]})
        if not base.keys() <= available:
            continue
        for s in storage:
            for n in (1, 2):
                for ids in combinations_with_replacement(sorted(set(gpus) & available), n):
                    wanted = base + Counter([s["id"], *ids])
                    for known, subtotal, items in baskets(wanted, offers):
                        fit = evaluate(p, [gpus[k] for k in ids], p["ram_gib"], p["dimm_count"],
                                       s["capacity_tb"], compat, hw, data["power_assumption"])
                        if fit["hard_blocks"]:
                            continue
                        extra = review.get("extras", {}).get(f'{p["id"]}/{n}')
                        complete = (isinstance(extra, list) and len(extra)==2 and
                                    all(type(v) is int for v in extra) and 0 <= extra[0] <= extra[1])
                        low = subtotal + (extra[0] if complete else 0)
                        high = subtotal + extra[1] if complete and known else None
                        if low > max(LIMITS):
                            continue
                        rows.append(dict(platform=p["id"], storage=s["id"], gpu=ids,
                                         stage="dual" if n==2 else "initial", items=items,
                                         low=low, high=high, compatibility=fit, purchase_ready=False,
                                         budgets={str(k):band(low, high, k) for k in LIMITS}))
    rows.sort(key=lambda x:(x["high"] is None, x["high"] or x["low"]))
    return dict(at=now.isoformat(), review_only=True, accepted=offers, pending=pending,
                available_parts=sorted(available), supported_parts=sorted(allowed), configurations=rows)


def report(home, write):
    prices = home/"comparable-prices.json"
    if not prices.exists():
        return
    path = home/"configuration-review.json"
    try:
        review = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        if not isinstance(review, dict) or any(not isinstance(review.get(k, {}), dict) for k in ("offers","extras")):
            raise ValueError("review format")
        result = build(json.loads(prices.read_text(encoding="utf8")), review)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        result = dict(error=str(exc), configurations=[], accepted=[], pending=[], review_only=True)
    write("configurations.json", json.dumps(result, ensure_ascii=False))
    html = ['<!doctype html><html lang="ru"><meta charset="utf-8"><title>Подбор сборок</title>',
            '<h1>Подбор сборок</h1><p>Предварительный расчёт. Проверьте питание, охлаждение, слоты и размеры.</p>',
            '<a href="configurations.json">Расчёты и причины исключения</a> · <a href="comparable-prices.html">Цены</a>',
            f'<p>Подтверждено лотов {len(result["accepted"])} · на проверке {len(result["pending"])}</p>']
    if result.get("error"):
        html.append('<p>Ошибка чтения данных. Проверьте configuration-review.json.</p>')
    elif not result["configurations"]:
        html.append('<p>Нет полных наборов в пределах 150 000 ₽. Уточните состав в configuration-review.json.</p>')
    labels = dict(within="в пределах", crosses="пересечение", over="выше", unknown="уточнить")
    for row in result["configurations"]:
        html.append(f'<h2>{escape(row["platform"])} · {escape(row["storage"])} · {escape(" + ".join(row["gpu"]))}</h2>')
        html.append(f'<p>{row["low"]}–{row["high"] or "?"} ₽ · '+
                    " · ".join(f'{k} ₽ — {labels[v]}' for k,v in row["budgets"].items())+'</p>')
        html.extend(f'<p><a href="{escape(x["url"])}">{escape(x["title"])}</a> · {x["goods"]} ₽</p>' for x in row["items"])
    write("configurations.html", "".join(html)+"</html>")
    return result
