"""Read-only, time-scoped audit of local collection by keyword and region."""
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
import json
from contextlib import closing
import sqlite3
import avito_flow as flow


def snapshot(db, groups, since):
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    state = {(r["target"], r["rf"]): r for r in flow.audit(db)}
    routes = defaultdict(set)
    for k, rf, n in db.execute("""SELECT target,rf,requested FROM page_events
            WHERE at>=? AND actual=requested AND state NOT IN ('gap','error')""", (since,)):
        routes[k, rf].add(n)
    lanes = defaultdict(set)
    pending = set()
    for lid, target, origin, checked, failed in db.execute("""SELECT id,source,origin,checked,failed
            FROM qualified JOIN inbox USING(id)"""):
        lanes[target, int(origin == "rf")].add(lid)
        if not checked or failed:
            pending.add(lid)
    batch_ids = set()
    batches = blocked = 0
    for ids, count in db.execute("""SELECT ids,blocked FROM detail_batches
            WHERE width=4 AND interval=8 AND started>=?""", (datetime.fromisoformat(since).timestamp(),)):
        batches += 1
        blocked += count
        batch_ids.update(json.loads(ids))
    saved = {r[0] for r in db.execute("SELECT DISTINCT id FROM details WHERE at>=?", (since,))}
    current = db.execute("SELECT run,status,coverage FROM scans ORDER BY run DESC LIMIT 1").fetchone()
    retry = json.loads(current["coverage"]).get("_retry") or {}
    last = db.execute("SELECT max(at) FROM flow_events").fetchone()[0]
    result = []
    for group in groups:
        if not group.get("enabled", True):
            continue
        for rf in (0, 1):
            key = group["id"], rf
            ids = lanes[key]
            row = state.get(key, {})
            result.append([group["query"], "РФ" if rf else "СПб", row.get("state", "—"),
                           row.get("depth", 0), len(routes[key]), len(ids),
                           len(ids & batch_ids), len(ids & saved), len(ids & pending)])
    return dict(run=current["run"], status=current["status"], retry=retry.get("retry_at"),
                last=last, since=since, batches=batches, blocked=blocked,
                attempts=len(batch_ids), saved=len(saved), pending=len(pending), rows=result)


def render(data):
    rows = data["rows"]
    table = "".join("<tr>"+"".join("<td>"+escape(str(v))+"</td>" for v in row)+"</tr>" for row in rows)
    return f"""<!doctype html><html lang="ru"><meta charset=utf-8><meta http-equiv="refresh" content="60">
<title>Авито · контроль обхода</title><style>body{{font:16px/1.5 system-ui;margin:3%;color:#163855}}
th,td{{text-align:left;padding:9px}}th{{position:sticky;top:0;color:white;background:#164963}}
tr:nth-child(even){{background:#eff5f6}}table{{width:100%;border-collapse:collapse}}</style>
<h1>Проверка обхода · {len(rows)} направлений</h1>
<p>Цикл {data['run']} · последняя операция {data['last']} · следующий повтор {data['retry'] or '—'} · время UTC</p>
<p>С {data['since']} зафиксировано групп 4 × 8 — {data['batches']}, уникальных ID в группах — {data['attempts']},
ограничений по вкладкам — {data['blocked']}. Сохранено во всех режимах — {data['saved']}. Осталось — {data['pending']}.</p>
<p>История показывает состояние навигации и глубину прохода. В новых страницах учитывается совпадение номера с запрошенным.
Для исключения дублей карточка привязана к одному исходному запросу из очереди. Счётчики 4 × 8 и сохранений отсчитываются от начала наблюдения.
<a href="page-audit.html">Расшифровка переходов</a></p>
<table><tr><th>Запрос<th>Регион<th>История<th>Глубина<th>Новых номеров страниц<th>Всего ID<th>ID в 4 × 8<th>Сохранено<th>Осталось</tr>{table}</table></html>"""


def refresh(home, groups, since, write):
    with closing(sqlite3.connect((home/"market.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        data = snapshot(db, groups, datetime.fromisoformat(since).astimezone(timezone.utc).isoformat())
    write("cycle-audit.html", render(data))
    write("cycle-audit.json", json.dumps(data, ensure_ascii=False, indent=2))
    return data


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("since", type=datetime.fromisoformat)
    args = parser.parse_args()
    if not args.since.tzinfo:
        parser.error("Specify timezone")
    home = flow.a.HOME
    groups = json.loads((home/"config.json").read_text(encoding="utf-8-sig"))["groups"]
    data = refresh(home, groups, args.since.isoformat(), flow.a.write)
    rows = data.pop("rows")
    print(len(rows), sum(bool(x[4]) for x in rows), sum(x[-1] for x in rows), data)


if __name__ == "__main__":
    main()
