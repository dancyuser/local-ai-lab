"""Offline Avito intake diagnostics. Evaluate routing ideas without mutating the collector."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from html import escape
import json
from pathlib import Path
import re
import sqlite3

from avito_catalog import LABELS
from avito_filter_audit import matrix
from avito_preliminary import NAMES, suggest
from avito_stream import classify

USEFUL = ("strict", "promising", "lot", "multi")
SCENARIOS = {
    "saved_miss": "Отсеять без исходного совпадения",
    "title_miss": "Отсеять без совпадения в заголовке",
    "accessory": "Отложить аксессуары и готовые ПК",
    "narrow": "Также отложить явные несовпадения SP3 и i7",
}


def defer_reason(source, title):
    """Only a lower reading priority. Never remove observations or assume a model."""
    text = " ".join(title.casefold().split())
    if re.search(r"[+]|комплект|сборк|одним лотом|по отдельности|на выбор|ассортимент|прайс", text):
        return None
    guess = suggest(title)
    if guess in ("system", "accessory"):
        return "accessory"
    if source == "sp3-kit" and re.search(
            r"^(петли|динамики|звуковая карта|крышки сокета|сжо|система жидкостного охлаждения)\b", text):
        return "sp3"
    if source == "i7-x99" and re.fullmatch(
            r"(?:(?:процессор|intel|core|cpu)\s+)*i7[ -]?(?:3820|3930[kк]|4820[kк]|4930[kк])"
            r"(?:[ ,]+(?:lga[ -]?2011|[\d.,]+ *(?:ghz|ггц)))*", text):
        return "i7"
    return None


def counts(items):
    tiers = Counter(r["tier"] for r in items)
    return dict(total=sum(tiers.values()), useful=sum(tiers[k] for k in USEFUL), tiers=tiers)


def analyze(preliminary, catalog, config, prices=None):
    groups = [g for g in config["groups"] if g.get("enabled", True)]
    if not groups:
        raise ValueError("No active search groups")
    original = {}
    for item in preliminary:
        if item["id"] in original:
            raise ValueError("Duplicate preliminary ID")
        original[item["id"]] = item
    rows = catalog["rows"]
    scenarios = defaultdict(list)
    queries = defaultdict(list)
    regions = defaultdict(list)
    postponed = []
    for r in rows:
        old = original.pop(r["id"], None)
        if old is None or any(r[key] != old[key] for key in (
                "title", "query", "detail_at", "last_seen", "status", "region", "pending")
                ) or r["price"] != old["last_price"]:
            raise ValueError("Duplicate ID or changed search snapshot")
        if r["tier"] not in LABELS or (r["tier"] == "archive") != (r["status"] != "в выдаче"):
            raise ValueError("Unexpected tier or visibility")
        queries[r["query"]].append(r)
        regions[r["region"]].append(r)
        if not old["matched"]:
            scenarios["saved_miss"].append(r)
        # Replay the original title against ALL current enabled rules, never description or attributes.
        card = classify(old, groups)
        if not card or card["id"] != r["id"]:
            raise ValueError("Source would fail basic intake independently of the model")
        if not card["target"]:
            scenarios["title_miss"].append(r)
        reason = defer_reason(r["query"], r["title"])
        if reason:
            scenarios["narrow"].append(r)
            if reason == "accessory":
                scenarios["accessory"].append(r)
            postponed.append(dict(id=r["id"], query=r["query"], tier=r["tier"], reason=reason))
    if original:
        raise ValueError("Incomplete catalog")
    tiers = counts(rows)
    archive = Counter(r["status"] for r in rows if r["tier"] == "archive")
    reread = Counter(r["reason"] for r in rows if r["tier"] == "reread")
    visible = len(rows) - sum(archive.values())
    impact = {}
    if prices is not None:
        if prices["at"] != catalog["at"] or prices["total"] != len(rows):
            raise ValueError("Price report from another snapshot")
        parts = [r for group in prices["groups"] for r in group["sources"]]
        kits = prices["kits"]
        cohort = {r["id"]:r for r in rows}
        if len({item["id"] for item in parts+kits}) != len(parts)+len(kits):
            raise ValueError("Duplicate price source")
        for item in parts+kits:
            r = cohort.get(item["id"])
            if not r or any(r[k] != item[k] for k in ("price","tier","title")):
                raise ValueError("Mismatched price source")
        for name in SCENARIOS:
            affected = {r["id"] for r in scenarios[name]}
            impact[name] = dict(parts=sum(r["id"] in affected for r in parts),
                                kits=sum(r["id"] in affected for r in kits))
    return dict(price_impact=impact, at=catalog["at"], **tiers, visible=visible, evaluated=visible-sum(reread.values()),
                archive=archive, reread=reread, categories=Counter(g["category"] for g in groups),
                scenarios={k: counts(scenarios[k]) for k in SCENARIOS}, postponed=postponed,
                by_region={k:counts(v) for k,v in regions.items()},
                by_query={k:counts(v) for k,v in sorted(queries.items(),key=lambda pair:-len(pair[1]))})


def observations(db, config, at):
    """Bound first-page evidence to the snapshot even when the collector keeps running."""
    end = datetime.fromisoformat(at)
    if end.utcoffset() is None:
        raise ValueError("Snapshot timezone required")
    revision = config["audit_revision"]
    with closing(sqlite3.connect(":memory:")) as frozen:
        frozen.row_factory = sqlite3.Row
        frozen.execute("CREATE TABLE filter_checks(at,target,rf,page,report)")
        frozen.executemany("INSERT INTO filter_checks VALUES(?,?,?,?,?)", db.execute(
            """SELECT at,target,rf,page,report FROM filter_checks
               WHERE page=1 AND json_extract(report,'$.version')=? AND julianday(at)<=julianday(?)
               ORDER BY rowid""", (revision, at)))
        checks = matrix(frozen, config["groups"], "", revision)
    start = (end-timedelta(days=1)).isoformat()
    reads, distinct = db.execute("""SELECT count(*),count(DISTINCT id) FROM details
        WHERE julianday(at)>julianday(?) AND julianday(at)<=julianday(?)""", (start,at)).fetchone()
    routes = [{k:r[k] for k in ("id","region","category","path","at","status","missing")}
              for r in checks["routes"]]
    return dict(revision=revision, first_pages=checks["summary"], routes=routes,
                reads_24h=reads, distinct_24h=distinct)


def render(d):
    def table(columns, rows):
        head = "".join("<th>"+escape(str(c))+"</th>" for c in columns)
        body = "".join("<tr>"+"".join("<td>"+escape(str(v))+"</td>" for v in r)+"</tr>" for r in rows)
        return "<table><thead><tr>"+head+"</tr></thead><tbody>"+body+"</tbody></table>"

    def distribution(items, names):
        cols = (*USEFUL,"review","excluded","reread","archive")
        return table(["Группа","Всего","4 раздела",*(LABELS[k] for k in cols)],
                     ([names.get(key,key), row["total"],row["useful"],
                       *(row["tiers"].get(k,0) for k in cols)] for key,row in items.items()))

    tier = d["tiers"]
    obs = d["observations"]
    sections = [
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Поиск и отбор</title>',
        '<style>body{max-width:1400px;margin:3%;color:#162f42;font:16px/1.5 system-ui}'
        'table{border-collapse:collapse}th,td{padding:6px 10px;border-bottom:1px solid #cedcdf;'
        'text-align:right}td:first-child,th:first-child{text-align:left}th{background:#e4eff4}'
        'p{max-width:92ch}a{color:#07646b}</style>',
        '<a href="catalog.html">Каталог</a> · <a href="search-diagnostics.json">Данные</a>',
        '<h1>Охват поиска и потери при отборе</h1>',
        f'<p>Снимок {escape(d["at"])}. Счёт ведётся по уникальным ID, уже попавшим в локальную базу.</p>',
        table(["Этап","ID"],[
            ("Все наблюдавшиеся",d["total"]),("В выдаче",d["visible"]),
            ("С актуальным разбором",d["evaluated"]),
            ("Помимо ручной проверки и исключённых",d["useful"]),
            ("Только строгие и перспективные",tier.get("strict",0)+tier.get("promising",0)),
            ("Только строгие",tier.get("strict",0))]),
        '<p>Строки воронки вложены. Четыре раздела включают строгие, перспективные, '
        'комплекты и несколько позиций. Комплекты и ассортимент требуют сверки цен.</p>',
        table(["Архив и ожидание разбора","ID"],[*d["archive"].items(),*d["reread"].items()]),
        f'<p>За 24 часа до снимка во всей базе сохранено {obs["reads_24h"]} чтений '
        f'по {obs["distinct_24h"]} ID. Среди них возможны уже ушедшие из выдачи. '
        'Архив сохраняет историю цен. Пропуск не подтверждает продажу.</p>',
        '<h2>Что затронули бы более жёсткие фильтры</h2>',
        '<p>Показаны затронутые ID. Сценарии пересекаются. Первый использует сохранённый признак '
        'совпадения, второй заново проверяет только заголовок по всем включённым правилам текущего '
        'конфига. Последние два сценария предлагают снизить приоритет чтения, сохранив историю. '
        'Нельзя оценить по этим числам точность на новых данных или считать все затронутые ID мусором.</p>',
        distribution(d["scenarios"],SCENARIOS),
        ('<h2>Какие источники цен затронуты</h2><p>Сверка с <a href="orientation.html">ценовыми '
         'ориентирами</a> также учитывает подходящие архивные и ожидающие чтения ID.</p>'+
         table(["Сценарий","Отдельные компоненты","Комплекты"],
               ([SCENARIOS[k],v["parts"],v["kits"]] for k,v in d["price_impact"].items()))
         if d.get("price_impact") else ""),
        '<h2>Где искали</h2>',
        table(["Категория","Запросы"],((NAMES.get(k,k),v) for k,v in d["categories"].items())),
        '<p>Каждый запрос идёт по СПб и по России с доставкой. Комплекты ищутся в общем разделе '
        'комплектующих. Проверка последних первых страниц на дату снимка приведена ниже.</p>',
        distribution(d["by_region"],{"spb":"СПб","rf":"РФ"}),
        '<h2>По последнему запросу</h2><p>Один ID мог встретиться по нескольким запросам. '
        'Учитывается последнее записанное поле источника. Регион определяется при первом допуске. '
        'Доля целей в этих группах зависит и от очерёдности чтения.</p>',
        distribution(d["by_query"],{}),
        '<h2>Проверка первых страниц</h2>',
        '<p>Используется текущая конфигурация и последний записанный ответ каждой первой страницы '
        'до снимка в той же версии проверки. Статус локальной проверки означает применение рейтинга '
        'сборщиком. Охват всех страниц не подтверждён.</p>',
        table(["Запрос","Регион","Путь","Фильтры"],(
            [r["id"],r["region"],r["path"] or "—",{"local":"Рейтинг локально","confirmed":"На сайте",
                "failed":"Ошибка","waiting":"Нет данных"}[r["status"]]] for r in obs["routes"])),
        '</html>']
    return "".join(sections)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path,help="Directory with preliminary.jsonl and comparable-prices.json")
    parser.add_argument("catalog",type=Path,help="Catalog JSON from a replay of that snapshot")
    args = parser.parse_args()
    base = args.snapshot
    config = json.loads((base.parent/"config.json").read_text(encoding="utf-8-sig"))
    catalog = json.loads(args.catalog.read_text(encoding="utf8"))
    if json.loads((base/"comparable-prices.json").read_text(encoding="utf8"))["at"] != catalog["at"]:
        raise ValueError("Mismatched snapshot time")
    reference = args.catalog.with_name("orientation.json")
    prices = json.loads(reference.read_text(encoding="utf8")) if reference.is_file() else None
    with (base/"preliminary.jsonl").open(encoding="utf8") as f:
        report = analyze(map(json.loads,f), catalog, config, prices)
    with closing(sqlite3.connect((base.parent/"market.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        report["observations"] = observations(db,config,catalog["at"])
    folder = args.catalog.parent
    (folder/"search-diagnostics.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    (folder/"search-diagnostics.html").write_text(render(report),encoding="utf8")
    print(report["scenarios"])
    print(report["price_impact"])
    print(report["observations"]["first_pages"])


if __name__ == "__main__":
    main()
