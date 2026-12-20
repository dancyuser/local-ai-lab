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
    return summarize(points, listing)


def summarize(points, listing=None):
    observations = defaultdict(lambda: defaultdict(set))
    for lid, at, price in points:
        if not lid or not at or (listing is not None and lid != listing):
            continue
        stamp = datetime.fromisoformat(at.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Missing UTC offset in observation")
        prices = observations[lid][stamp.astimezone(timezone.utc)]
        if isinstance(price, int) and 0 < price <= 150000:
            prices.add(price)
    spans = []
    rows = []
    rises = drops = conflicts = comparable = changed = 0
    for lid, times in sorted(observations.items()):
        stamps = sorted(times)
        hours = (stamps[-1] - stamps[0]).total_seconds() / 3600
        if len(stamps) > 1:
            spans.append(hours)
        history = []
        n = 0
        for stamp in stamps:
            prices = times[stamp]
            if len(prices) > 1:
                conflicts += 1
            if len(prices) != 1:
                continue
            n += 1
            price = next(iter(prices))
            if history:
                delta = price - history[-1]["rub"]
                if not delta:
                    continue
                rises += delta > 0
                drops += delta < 0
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
                rows=rows)


def read_points(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    points = []
    for table, fields in (("search_observations","at,price"), ("seen","at,price"), ("offer_prices","at,price"), ("details","at,NULL"),
                          ("presence","last_seen,NULL"), ("inbox","at,NULL"), ("qualified","since,NULL")):
        if table in tables:
            points.extend(db.execute(f"SELECT id,{fields} FROM {table}"))
    return points


def model_points(db):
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

    def point(lid,at,price,city,title):
        if not city or type(price) is not int or not 0 < price <= 150000:
            return
        model = identify(title)
        if model:
            region = "СПб" if city == "sankt-peterburg" else "Прочие города"
            yield lid,at,price,model,region,city," ".join(title.casefold().split())

    if db.execute("SELECT 1 FROM sqlite_master WHERE name='search_observations'").fetchone():
        for row in db.execute("SELECT id,at,price,city,title FROM search_observations"):
            yield from point(*row)
    if "data" not in {r[1] for r in db.execute("pragma table_info(seen)")}:
        return
    for lid,at,price,data in db.execute("SELECT id,at,price,data FROM seen"):
        item = json.loads(data or "{}")
        if item.get("mixed") or item.get("seller_issue"):
            continue
        if item.get("stream") and (not 4.7 <= (item.get("rating") or 0) <= 5 or
                item.get("city") != "sankt-peterburg" and item.get("delivery") is not True):
            continue
        yield from point(lid,at,price,item.get("city"),item.get("title") or "")


def windows(db, end):
    points = []
    first = {}
    conflicts = defaultdict(set)
    for lid, at, price in read_points(db):
        if not lid or not at:
            continue
        stamp = datetime.fromisoformat(at.replace("Z", "+00:00"))
        if stamp > end:
            continue
        first[lid] = min(first.get(lid, stamp), stamp)
        if stamp >= end - timedelta(days=30):
            points.append((lid, stamp, price))
            if type(price) is int and 0 < price <= 150000:
                conflicts[lid,stamp].add(price)
    eligible = []
    for lid, at, price, model, region, city, title in model_points(db):
        stamp = datetime.fromisoformat(at.replace("Z", "+00:00"))
        if len(conflicts.get((lid,stamp), ())) == 1:
            eligible.append((stamp,lid,price,model,region,city,title))
    eligible.sort()
    periods = []
    for days in (7,14,30):
        start = end - timedelta(days=days)
        sample = [(lid,stamp.isoformat(),price) for lid,stamp,price in points if stamp >= start]
        stats = summarize(sample)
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
    <p>Таблицы включают последнюю подходящую цену по ID за период до 150 000 ₽ включительно.
    Модель определена по заголовку, регион по городу карточки. Состояние и комплектность требуют проверки.
    Медиана доступна от трёх ID, квартили от четырёх. Возможные дубли совпадают по заголовку,
    модели, городу и цене. Их ID не объединяются. Если история короче периода, сводка неполная.</p>''',
    f'<p>Начало сохранённых наблюдений {result["earliest"] or "—"} · расчёт {result["at"]}</p>']
    for p in result["periods"]:
        html.append(f"""<h2>{p['days']} дней</h2><p>Объявлений {p['listings']} · новых {p['first_observed']}
        · повторно видели {p['multiple_sightings']} · медиана интервала в часах {p['median_repeat_span_hours'] if p['multiple_sightings'] else '—'}
        · снижений {p['price_decreases']} · повышений {p['price_increases']}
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
