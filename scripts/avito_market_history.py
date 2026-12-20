"""Offline observation spans and listing-price changes. No sale inference."""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import sqlite3
from statistics import median, quantiles
from html import escape
import re

DEFAULT = Path(__file__).resolve().parents[1] / "private/avito/market.sqlite"


def audit(path, listing=None):
    """Load a consistent snapshot. Release the reader before aggregation."""
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(db, pages=128)
        points = read_points(db)
        titles = versions(db)
    return summarize(points, listing, versions=titles)


def utc(at):
    stamp = datetime.fromisoformat(at.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing UTC offset in observation")
    return stamp.astimezone(timezone.utc)


def summarize(points, listing=None, *, versions=None):
    versions = versions or {}
    observations = defaultdict(lambda: defaultdict(set))
    for lid, at, price in points:
        if not lid or not at or (listing is not None and lid != listing):
            continue
        prices = observations[lid][utc(at)]
        if type(price) is int and 0 < price <= 150000:
            prices.add(price)
    spans = []
    rows = []
    rises = drops = conflicts = comparable = changed = 0
    same_title = changed_title = unknown_title = 0
    for lid, times in sorted(observations.items()):
        stamps = sorted(times)
        hours = (stamps[-1] - stamps[0]).total_seconds() / 3600
        if len(stamps) > 1:
            spans.append(hours)
        history = []
        previous_title = None
        n = 0
        for stamp in stamps:
            prices = times[stamp]
            if len(prices) > 1:
                conflicts += 1
                previous_title = None
            if len(prices) != 1:
                continue
            n += 1
            price = next(iter(prices))
            earlier, previous_title = previous_title, versions.get((lid,stamp))
            if history:
                delta = price - history[-1]["rub"]
                if not delta:
                    continue
                rises += delta > 0
                drops += delta < 0
                if not earlier or not previous_title:
                    unknown_title += 1
                elif earlier != previous_title:
                    changed_title += 1
                else:
                    same_title += 1
            history.append(dict(at=stamp.isoformat(), rub=price))
        comparable += n >= 2
        changed += len(history) > 1
        if listing is not None or len(history) > 1:
            rows.append(dict(id=lid, first=stamps[0].isoformat(), last=stamps[-1].isoformat(),
                             observed_hours=round(hours, 3), priced_times=n, history=history))
    return dict(scope="Observed listing prices 1..150000 RUB, all categories. "
                      "Spans are between recorded sightings, not continuous availability or sales. "
                      "Conflicting prices at the same time are skipped.",
                listings=len(observations), multiple_sightings=len(spans),
                median_repeat_span_hours=round(median(spans), 3) if spans else None,
                multiple_priced_times=comparable, changed_listings=changed,
                price_increases=rises, price_decreases=drops, conflicting_times=conflicts,
                price_changes_same_title=same_title, price_changes_changed_title=changed_title,
                price_changes_unknown_title=unknown_title, rows=rows)


def read_points(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    points = []
    for table, fields in (("search_observations","at,price"), ("seen","at,price"), ("offer_prices","at,price"), ("details","at,NULL"),
                          ("presence","last_seen,NULL"), ("inbox","at,NULL"), ("qualified","since,NULL")):
        if table in tables:
            points.extend(db.execute(f"SELECT id,{fields} FROM {table}"))
    return points


def event_index(db):
    """Evidence indexed by listing and UTC instant. Never apply a future card to a prior price."""
    from avito_observation_quality import rubles, unreliable
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    titles, cities, prices = {}, {}, {}
    blocked = set()

    def add(key, price, city, title):
        if isinstance(title, str) and title.strip():
            title = " ".join(title.casefold().split())
            if titles.setdefault(key,title) != title:
                titles[key] = None
                blocked.add(key)
        if city and cities.setdefault(key,city) != city:
            blocked.add(key)
        if price is not None and prices.setdefault(key,price) != price:
            blocked.add(key)

    if "search_observations" in tables:
        for lid,at,price,city,title in db.execute("SELECT id,at,price,city,title FROM search_observations"):
            if lid and at:
                add((lid,utc(at)),price,city,title)
    if "seen" in tables:
        data = "data" if any(r[1]=="data" for r in db.execute("PRAGMA table_info(seen)")) else "NULL"
        for lid,at,price,blob in db.execute(f"SELECT id,at,price,{data} FROM seen"):
            if not lid or not at:
                continue
            key = lid,utc(at)
            item = json.loads(blob or "{}")
            city = item.get("city")
            add(key,price,city,item.get("title"))
            if item.get("mixed") or item.get("seller_issue"):
                blocked.add(key)
            if item.get("stream"):
                rating = item.get("rating")
                if (type(rating) not in (float,int) or not 4.7 <= rating <= 5 or
                        (cities.get(key) != "sankt-peterburg" and item.get("delivery") is not True)):
                    blocked.add(key)
    if "offer_prices" in tables:
        for lid,at,price in db.execute("SELECT id,at,price FROM offer_prices"):
            if lid and at:
                key = lid,utc(at)
                if key in prices and price is not None and prices[key] != price:
                    blocked.add(key)
    if "details" in tables and any(r[1]=="data" for r in db.execute("PRAGMA table_info(details)")):
        for lid,at,blob in db.execute("SELECT id,at,data FROM details"):
            if not lid or not at:
                continue
            key = lid,utc(at)
            item = json.loads(blob or "{}")
            if key in prices:
                add(key,None,None,item.get("currentTitle"))
                if ((item.get("currentPrice") and rubles(item["currentPrice"]) != prices[key]) or
                        unreliable(item.get("description") or "")):
                    blocked.add(key)
    return titles, cities, prices, blocked


def versions(db):
    """A normalized title is a change signal, not proof of an identical lot."""
    return event_index(db)[0]


def model_points(db, *, events=None):
    """Use evidence from that exact sighting, never a later listing title."""
    from functools import lru_cache
    from avito_price_audit import exact_targets

    from avito_observation_quality import unreliable

    @lru_cache(maxsize=16384)
    def identify(title):
        title = " ".join(title.casefold().split())
        if unreliable(title) or re.search(r"\b(?:с процессором|с памятью|с материнской платой|пк|компьютер|системный блок|ryzen|i[3579][ -]?\d{4,5}|ферма|майнинг ферма|на запчасти|муляж)\b",title):
            return None
        matches = exact_targets(title)
        return next(iter(matches)) if len(matches)==1 else None

    titles, cities, prices, blocked = events or event_index(db)
    for key, price in prices.items():
        city, title = cities.get(key), titles.get(key)
        if key in blocked or not city or not title or type(price) is not int or not 0 < price <= 150000:
            continue
        model = identify(title)
        if model:
            region = "СПб" if city == "sankt-peterburg" else "Прочие города"
            yield key[0],key[1].isoformat(),price,model,region,city,title


def windows(db, end):
    points = []
    first = {}
    last_priced = {}
    for lid, at, price in read_points(db):
        if not lid or not at:
            continue
        stamp = utc(at)
        if stamp > end:
            continue
        first[lid] = min(first.get(lid, stamp), stamp)
        if stamp >= end - timedelta(days=30):
            points.append((lid, stamp, price))
            if price is not None:
                last_priced[lid] = max(stamp,last_priced.get(lid,stamp))
    eligible = []
    events = event_index(db)
    for lid, at, price, model, region, city, title in model_points(db, events=events):
        stamp = utc(at)
        if stamp == last_priced.get(lid):
            eligible.append((stamp,lid,price,model,region,city,title))
    eligible.sort()
    periods = []
    for days in (7,14,30):
        start = end - timedelta(days=days)
        sample = [(lid,stamp.isoformat(),price) for lid,stamp,price in points if stamp >= start]
        stats = summarize(sample, versions=events[0])
        if days != 30:
            stats.pop("rows")
        latest = {}
        for stamp,lid,price,model,region,city,title in eligible:
            if stamp >= start:
                latest[lid] = (price,model,region,city,title)
        grouped = defaultdict(dict)
        duplicates = defaultdict(list)
        for lid,(price,model,region,city,title) in latest.items():
            grouped[model,region][lid] = price
            duplicates[model,city,title,price].append(lid)
        groups = []
        for (model,region), prices in sorted(grouped.items()):
            values = list(prices.values())
            q1,mid,q3 = quantiles(values, n=4, method="inclusive") if len(values)>=4 else (None,)*3
            groups.append(dict(model=model,region=region,count=len(prices),q1=q1,
                               median=mid if len(values)>=4 else median(values) if len(values)==3 else None,
                               q3=q3,prices=prices))
        periods.append(dict(days=days,start=start.isoformat(),first_observed=sum(t>=start for t in first.values()),
                            groups=groups, possible_duplicates=[ids for ids in duplicates.values() if len(ids)>1],
                            **stats))
    return dict(at=end.isoformat(),earliest=min(first.values()).isoformat() if first else None, periods=periods)


def report(db,write):
    result = windows(db,datetime.now(timezone.utc))
    write("market-history.json",json.dumps(result,ensure_ascii=False))
    html = ['''<!doctype html><html lang="ru"><meta charset="utf-8"><title>История цен</title>
    <style>body{font:16px/1.5 system-ui;margin:4%;color:#153451}table{border-collapse:collapse}
    td,th{padding:6px 12px;text-align:right;border-bottom:1px solid #ccdbe0}</style>
    <h1>История цен объявлений</h1><a href="market-history.json">Данные и ID</a>
    <p>Сводка охватывает все ID. Новые — впервые замеченные в базе. Изменения учитываются по парам
    наблюдений внутри периода. Интервал наблюдений не подтверждает непрерывное наличие или продажу.</p>
    <p>Таблицы включают последнюю записанную цену по ID за период до 150 000 ₽ включительно,
    если она однозначна и модель распознана. Изменение заголовка может указывать на смену товара.
    Совпадение заголовков не гарантирует одинаковый состав.
    Модель определена по заголовку, регион по городу карточки. Состояние и комплектность требуют проверки.
    Медиана доступна от трёх ID, квартили от четырёх. Возможные дубли совпадают по заголовку,
    модели, городу и цене. Их ID не объединяются. Если история короче периода, сводка неполная.</p>''',
    f'<p>Начало сохранённых наблюдений {result["earliest"] or "—"} · расчёт {result["at"]}</p>']
    for p in result["periods"]:
        html.append(f"""<h2>{p['days']} дней</h2><p>Объявлений {p['listings']} · новых {p['first_observed']}
        · повторно видели {p['multiple_sightings']} · медиана интервала в часах {p['median_repeat_span_hours'] if p['multiple_sightings'] else '—'}
        · снижений {p['price_decreases']} · повышений {p['price_increases']}
        · изменений цены со сменой заголовка {p['price_changes_changed_title']}
        · без сравнимых заголовков {p['price_changes_unknown_title']}
        · групп возможных дублей {len(p['possible_duplicates'])}</p>
        <table><tr><th>Модель<th>Регион<th>ID<th>Q1, ₽<th>Медиана, ₽<th>Q3, ₽""")
        for g in p["groups"]:
            html.append("<tr>"+"".join("<td>"+escape(str(g[k] if g[k] is not None else "—"))
                          for k in ("model","region","count","q1","median","q3")))
        html.append("</table>")
    write("market-history.html","".join(html)+"</html>")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT)
    parser.add_argument("--id", help="Show one listing including unchanged prices")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    report = audit(args.db, args.id)
    if args.summary:
        report.pop("rows")
    print(json.dumps(report, indent=2))
