"""Reproducible wall-clock benchmark of actual database writes, without browser traffic."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone, timedelta
from html import escape
import json
import sqlite3
import sys

import avito_hourly as a
import avito_flow as flow


def measure(db, start, baseline, groups, now=None):
    end = start + timedelta(hours=1)
    now = now or datetime.now(timezone.utc)
    stop = min(now, end)
    period = (start.isoformat(timespec="seconds"), stop.isoformat(timespec="seconds"))
    events = list(db.execute("""SELECT * FROM flow_events WHERE rowid>? AND at>=? AND at<?
                            ORDER BY rowid""", (baseline["flow"], *period)))
    details = {row[0] for row in db.execute("SELECT DISTINCT id FROM details WHERE at>=? AND at<?", period)}
    saved = {x["task"] for x in events if x["kind"]=="detail" and x["result"]=="saved"} & details
    scanned = set()
    by_lane, by_time = Counter(), Counter()
    for x in events:
        if x["result"]=="saved" and x["task"] in saved and x["task"] not in scanned:
            by_lane[x["lane"]] += 1
            by_time[int((datetime.fromisoformat(x["at"])-start).total_seconds()//600)] += 1
            scanned.add(x["task"])
    last = events[-1] if events else dict(backlog=baseline["pending"], total=baseline["total"])
    interruptions = []
    for run, raw in db.execute("SELECT run,coverage FROM scans"):
        for event in json.loads(raw).get("_interruptions", {}).get("events", []):
            if period[0] <= event["at"] < period[1]:
                interruptions.append(dict(run=run, at=event["at"], signal=event.get("signal"),
                                          manual=bool(event.get("manual"))))
    blocked = db.execute("""SELECT coalesce(sum(blocked),0) FROM detail_batches
                WHERE started>=? AND started<?""", (start.timestamp(),stop.timestamp())).fetchone()[0]
    seen = {}
    missing = {}
    unconfirmed = Counter()
    gaps = Counter()
    for row in db.execute("SELECT * FROM page_events WHERE rowid>? AND at>=? AND at<?", (baseline["pages"], *period)):
        key = row["target"],row["rf"]
        if row["actual"]==row["requested"] and row["state"] not in ("gap","error"):
            seen.setdefault(key,set()).add(row["actual"])
            flags=set(json.loads(row["missing"])) & {"q","f","d","pmax"}
            missing.setdefault(key,set()).update(flags)
            unconfirmed.update(flags)
        else:
            gaps[key] += 1
    chains = flow.coverage(db)
    recent_heads = dict()
    for target,rf,at in db.execute("""SELECT target,rf,max(at) FROM page_events
             WHERE requested=1 AND actual=1 AND state NOT IN ('gap','error') GROUP BY target,rf"""):
        recent_heads[target,rf]=at
    routes = []
    for g in groups:
        if not g.get("enabled",True):
            continue
        for rf in [0,1]:
            key=g["id"],rf
            route=chains.get(key,{})
            routes.append(dict(query=g["query"],region="РФ" if rf else "СПб",
                               pages=sorted(seen.get(key,[])), failures=gaps[key], missing=sorted(missing.get(key,[])),
                               completed=route.get("completed",0), ended=route.get("ended"),
                               terminal=route.get("terminal"), last_head=recent_heads.get(key)))
    exact,ratings,reviews,description=db.execute("""SELECT
          count(DISTINCT CASE WHEN json_extract(data,'$.published_at') IS NOT NULL THEN id END),
          count(DISTINCT CASE WHEN json_extract(data,'$.rating') IS NOT NULL THEN id END),
          count(DISTINCT CASE WHEN json_extract(data,'$.reviews') IS NOT NULL THEN id END),
          count(DISTINCT CASE WHEN length(json_extract(data,'$.description'))>0 THEN id END)
          FROM details WHERE at>=? AND at<? AND id IN (SELECT value FROM json_each(?))""",
          (*period,a.dump(list(saved)))).fetchone()
    return dict(fields=dict(exact_dates=exact,ratings=ratings,reviews=reviews,descriptions=description),
                unconfirmed_parameters=dict(unconfirmed),start=period[0],stop=period[1],complete=now>=end,unique=len(saved),
                errors=sum(e["kind"]=="detail" and e["result"]=="error" for e in events),
                lanes=dict(by_lane),ten_minutes=[by_time[i] for i in range(6)],interruptions=interruptions,
                blocked_details=blocked,initial=baseline["pending"],pending=last["backlog"],
                added=last["total"]-baseline["total"],routes=routes,
                reached=sum(bool(x["pages"]) for x in routes),
                historical_pages=sum(x["completed"] for x in routes),
                completed_all_time=sum(bool(x["completed"]) for x in routes))


def render(data):
    reasons={"single":"Короткая без навигации","no-next":"Нет следующей","empty":"Пустая выдача","last":"Последняя по навигации"}
    body="".join(f"<tr><td>{escape(x['query'])}<td>{x['region']}<td>{', '.join(map(str,x['pages'])) or '—'}"
                 f"<td>{x['failures']}<td>{', '.join(x['missing']) or '—'}<td>{x['completed'] or '—'}<td>{escape(x['ended'] or '—')}<td>{reasons.get(x['terminal'],'—')}<td>{escape(x['last_head'] or '—')}"
                 for x in data['routes'])
    return f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · контрольный час</title><style>body{{font:16px/1.5 system-ui;margin:4%;color:#133144}}
    td,th{{padding:8px;text-align:left}}th{{position:sticky;top:0;background:#134455;color:white}}
    tr:nth-child(even){{background:#eef5f7}}</style><h1>Контрольный час · {'завершён' if data['complete'] else 'идёт'}</h1>
    <p>UTC {data['start']} — {data['stop']}</p>
    <p>Уникальных карточек с сохранёнными данными <b>{data['unique']}</b>. Ошибок чтения {data['errors']}.
    Событий ожидания или ручной проверки {len(data['interruptions'])}. Ограничений в группах карточек {data['blocked_details']}.</p>
    <p>Очередь {data['initial']} → {data['pending']}. Добавлено ID {data['added']}.
    По 10 минут {', '.join(map(str,data['ten_minutes']))}.</p>
    <p>Направлений с подтверждёнными страницами за час {data['reached']} из {len(data['routes'])}.
    Пройдено до конца за всё время {data['completed_all_time']}. Суммарно {data['historical_pages']} страниц в последних завершённых цепочках с учётом пустых страниц.
    Исторические результаты и последние открытия первой страницы указаны на момент отчёта.</p>
    <p>Из сохранённых карточек с описанием {data['fields']['descriptions']}, точной датой {data['fields']['exact_dates']},
    рейтингом {data['fields']['ratings']}, числом отзывов {data['fields']['reviews']}.</p>
    <p>Если параметр менялся или исчезал из адреса, по ссылке нельзя подтвердить сохранение фильтра.
    q — запрос, f — фильтр продавца, d — доставка, pmax — предел цены. Номер страницы проверяется отдельно.</p>
    <table><tr><th>Запрос<th>Регион<th>Страницы за час<th>Сбои перехода за час<th>Не подтверждено по URL<th>Последняя страница за всё время<th>Завершено UTC<th>Признак окончания<th>Первую страницу последний раз видели UTC
    {body}</table></html>"""


if __name__=="__main__":
    with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute("BEGIN")
        run=int(sys.argv[1])
        token=str(run)+("-"+str(int(sys.argv[2])) if len(sys.argv)>2 else "")
        path=a.HOME/f"hour-{token}-baseline.json"
        if not path.exists():
            row=db.execute("SELECT coverage,config FROM scans JOIN plans USING(run) WHERE run=?",(run,)).fetchone()
            log=json.loads(row[0])
            base=dict(start=log["_rolling_started"],baseline=log["_rolling_baseline"],groups=json.loads(row[1])["groups"])
            a.write(path.name,a.dump(base))
        base=json.loads(path.read_text(encoding="utf8"))
        result=measure(db,datetime.fromisoformat(base["start"]),base["baseline"],base["groups"])
        a.write(f"hour-{token}.json",a.dump(result))
        a.write(f"hour-{token}.html",render(result))
        print(a.dump({k:v for k,v in result.items() if k!="routes"}))
