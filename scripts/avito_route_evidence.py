"""Read-only route audit. Publish only known search keys and counters."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

import avito_hourly as hourly
from avito_sweep import inspect

ROOT = Path(__file__).resolve().parents[1]
EXPANSION = frozenset("""kc3000-1 kc3000-4 990-2tb 980-2tb sn850x-2tb
    psu-1000 psu-850 psu-1200 case cooler cooler-sp3
    4060ti-16 5060ti-16 a4000 a4500 a5000""".split())


def configuration():
    public = json.loads((ROOT/"marketplace/watch/avito.example.json").read_text(encoding="utf8"))
    path = hourly.HOME/"config.json"
    local = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else public
    enabled = {g["id"]: g for g in local["groups"] if g.get("enabled", True)}
    # Never render local names, patterns, queries or URLs.
    groups = [g for g in public["groups"] if g["id"] in enabled and
              all(g.get(k) == enabled[g["id"]].get(k) for k in ("query", "category"))]
    return groups, local.get("audit_revision", 5)


def audit(db, groups, revision, now):
    """Keep page exposures, distinct sightings and successful detail reads separate."""
    original = db.row_factory
    db.row_factory = sqlite3.Row
    try:
        items = inspect(db, groups, revision)
        # Keep the failure visible until the page is actually verified.
        # Never emit browser text, URLs, IDs or diagnostic messages.
        last_checks = {}
        for target, rf, page, report, stamp in db.execute("""SELECT target,rf,page,report,at
                FROM filter_checks WHERE json_extract(report,'$.version')=? ORDER BY rowid""", (revision,)):
            check = json.loads(report)
            last_checks[target,rf,page] = (check.get("accepted"), "p" in (check.get("missing") or []), check.get("event_at", stamp))
        last_day = (now - timedelta(hours=24)).isoformat(timespec="seconds")
        # A listing may be present in several searches. Count it only once
        # per route, even after a page revisit or multiple detail refreshes.
        observed = {(r[0], r[1]): (r[2], r[3]) for r in db.execute("""
            SELECT p.target,p.rf,count(*),sum(EXISTS(
                SELECT 1 FROM details d WHERE d.id=p.id AND d.at>=?
            )) FROM presence p WHERE p.last_seen>=? AND p.misses=0
            GROUP BY p.target,p.rf""", (last_day, last_day))}
        rotation = {(t, rf): (stamp, start, expected) for t, rf, stamp, start, expected
                    in db.execute("SELECT target,rf,completed,started,expected FROM rotation WHERE revision=?",
                                  (revision,))}
        result = []
        for entry in items:
            chain = entry["chain"]
            key = entry["target"], entry["rf"]
            last, start, required = rotation.get(key, (0, None, 1))
            seen, read = observed.get(key, (0, 0))
            fresh = bool(chain) and chain[0]["at"] >= last_day
            check = last_checks.get((*key,entry["next"]))
            gap = None
            if entry["duplicate"]:
                gap = "повтор"
            elif check and not check[0] and (not chain or check[2] >= chain[-1]["at"]):
                gap = "номер страницы не подтверждён" if check[1] else "проверка не пройдена"
            elif entry["beyond"]:
                gap = "пропуск"
            result.append(dict(target=key[0], rf=key[1], new=key[0] in EXPANSION,
                pages=len(chain), rows=sum(p["rows"] for p in chain),
                passed=sum(p["passed"] for p in chain),
                local=sum(p["rating"]=="local" for p in chain),
                head=chain[0]["at"] if chain else None, fresh=fresh,
                end=chain[-1]["state"] if chain and not entry["next"] else None,
                next=entry["next"], gap=gap, due=required if start else None,
                recent_end=bool(last and last >= now.timestamp()-86400),
                seen24=seen, read24=read))
        return result
    finally:
        db.row_factory = original


def summary(rows):
    return dict(routes=len(rows), heads=sum(bool(x["head"]) for x in rows),
                fresh=sum(x["fresh"] for x in rows), completed=sum(bool(x["end"]) for x in rows),
                explicit=sum(x["end"] in ("empty","last") for x in rows),
                recent_end=sum(x["recent_end"] for x in rows),
                pages=sum(x["pages"] for x in rows), rows=sum(x["rows"] for x in rows),
                passed=sum(x["passed"] for x in rows), local=sum(bool(x["local"]) for x in rows),
                sightings24=sum(x["seen24"] for x in rows), reads24=sum(x["read24"] for x in rows))


def render(rows):
    lines = ["## Фактический охват поиска", "",
             "| Маршруты | Проверено первых страниц | Из них за 24 ч | До конца | Явный конец | Проверок рейтинга локально¹ |",
             "|---|---:|---:|---:|---:|---:|"]
    for label, subset in (("Все", rows), ("Из них добавленные", [x for x in rows if x["new"]])):
        s = summary(subset)
        lines.append(f"| {label} | {s['heads']} из {s['routes']} | {s['fresh']} | {s['completed']} | "
                     f"{s['explicit']} | {s['local']} |")
    new = summary([r for r in rows if r["new"]])
    lines += ["", f"Новые направления дали {new['rows']} показов на {new['pages']} страницах. "
              f"Прошли фильтры {new['passed']}. За сутки зарегистрировано {new['sightings24']} пар "
              f"«маршрут и объявление» без пропусков, из них с прочитанной карточкой — {new['reads24']}.",
              "", "¹ Число маршрутов, на которых рейтинг проверялся локально хотя бы на одной странице. "
              "Учитываются последовательные страницы с подтверждёнными фильтрами текущей версии. "
              "Страницы могли быть прочитаны в разные дни. Косвенный конец означает отсутствие следующей ссылки.",
              "", "<details><summary>По каждому маршруту</summary>", "",
              "| Поиск | Регион | Страниц | Показов | Прошли фильтры | За 24 ч | С карточкой за 24 ч | Конец или следующая страница |",
              "|---|---|---:|---:|---:|---:|---:|---|"]
    for x in sorted(rows, key=lambda x: (not x["new"], x["target"], x["rf"])):
        state = ("явный" if x["end"] in ("empty", "last") else "косвенный") if x["end"] else str(x["next"])
        if x["gap"]:
            state += " — " + x["gap"]
        lines.append(f"| {x['target']} | {'РФ' if x['rf'] else 'СПб'} | {x['pages']} | {x['rows']} | "
                     f"{x['passed']} | {x['seen24']} | {x['read24']} | {state} |")
    lines += ["", "Показы могут повторяться. За 24 ч считаем уникальные в рамках маршрута объявления "
              "без текущих пропусков и сколько из них удалось прочитать за тот же период. "
              "Совпадение с запросом требует проверки модели по карточке.", "", "</details>"]
    return "\n".join(lines)


def coverage_markdown(db):
    return render(audit(db, *configuration(), datetime.now(timezone.utc)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=hourly.HOME/"market.sqlite")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.db.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        rows = audit(db, *configuration(), datetime.now(timezone.utc))
    new = [x for x in rows if x["new"]]
    print(json.dumps(dict(total=summary(rows), expansion=summary(new), items=rows if args.all else new),
                     ensure_ascii=False, indent=2))
