"""Audit the last actual head observed for each configured route since a benchmark start."""
from collections import Counter
from contextlib import closing
from html import escape
from urllib.parse import urlsplit
import re
import json
import sqlite3
import sys

import avito_hourly as a
from avito_stream import query


def matrix(db, groups, since, revision=5):
    checks={}
    for record in db.execute("""SELECT * FROM filter_checks WHERE at>=? AND page=1
            AND coalesce(json_extract(report,'$.version'),?)=? ORDER BY rowid""",(since,revision,revision)):
        checks[record["target"],record["rf"]]=record
    routes=[]
    for g in groups:
        if not g.get("enabled",True):
            continue
        for rf in (0,1):
            record=checks.get((g["id"],rf))
            x=json.loads(record["report"]) if record else {}
            e=x.get("evidence",{})
            controls=x.get("controls",{})
            expected=query(g,rf)
            missing=list(x.get("missing",[]))
            if record:
                for name in ("q","s","pmax","f")+(("d",) if rf else ()):
                    if not e.get(name) or (e.get(name)=="control" and not controls.get(name)):
                        missing.append(name)
                if controls.get("d") is True and not rf:
                    missing.append("d")
                path=re.sub(r"-ASg[^/]+$","",urlsplit(expected["url"]).path)
                if x.get("path")!=path:
                    missing.append("route")
                if x.get("actual")!=1 or not x.get("accepted"):
                    missing.append("page")
                if e.get("f") not in ("control","local"):
                    missing.append("f")
                if e.get("f")=="local" and (x.get("excluded_rating") is None or x.get("excluded_rating")!=x.get("counts",{}).get("low",0)):
                    missing.append("local")
                counts=x.get("counts",{})
                if sum(counts.get(k,0) for k in ("low","scope","price","malformed","passed"))!=x.get("rows"):
                    missing.append("counts")
            status=("waiting" if not record else "failed" if missing else "local" if e["f"]=="local" else "confirmed")
            routes.append(dict(id=g["id"],query=g["query"],region="РФ" if rf else "СПб",
                               at=record["at"] if record else "",status=status,missing=sorted(set(missing)),
                               fields=e,checks=controls,category=expected["category"],path=x.get("path"),
                               rows=x.get("rows"),counts=x.get("counts",{}),attempts=x.get("attempts",[])))
    return dict(since=since,at=a.now(),summary=dict(Counter(x["status"] for x in routes)),routes=routes)


def render(data):
    out=[]
    labels={"confirmed":"Авито","local":"Рейтинг локально","failed":"Ошибка","waiting":"Ожидается"}
    methods={"control":"поле","url":"URL","local":"локально","path":"путь"}
    for row in data["routes"]:
        c=row["counts"]
        cells=[row["query"],row["region"],row["at"][11:19],labels[row["status"]],row["rows"],
               c.get("passed"),c.get("low"),c.get("price"),c.get("scope"),c.get("unknown_rating"),
               *[methods.get(row["fields"].get(k),"—") for k in ("q","pmax","f","d","s")],
               ", ".join(row["missing"])]
        out.append("<tr class="+row["status"]+">"+"".join("<td>"+escape(str(x if x is not None else "—")) for x in cells))
    s=data["summary"]
    return f"""<!doctype html><html lang=ru><meta charset=utf-8><title>Авито · проверка фильтров</title>
    <style>body{{font:15px/1.5 system-ui;margin:3%;color:#173852}}td,th{{padding:7px;text-align:left}}
    th{{position:sticky;top:0;background:#183852;color:white}}table{{border-collapse:collapse}}
    tr{{border-bottom:1px solid #ddd}}.local{{background:#fff4d9}}.failed{{background:#ffdfdc}}</style>
    <h1>Контроль первых страниц · {len(out)} направлений</h1>
    <p>UTC {data['since']} — {data['at']}. Фильтр рейтинга на сайте у {s.get('confirmed',0)} направлений,
    локальная проверка у {s.get('local',0)}, ошибок {s.get('failed',0)}, ожидают {s.get('waiting',0)}.</p>
    <p>Показан последний ответ первой страницы каждого направления.
    Строки выдачи могут повторяться между поисками. Допущенные строки проходят дедупликацию по ID.
    Неизвестный рейтинг при локальном отборе исключается. В СПб доставка не обязательна.</p>
    <table><tr><th>Запрос<th>Регион<th>UTC<th>Результат<th>Строк<th>Допущено<th>Отсев по рейтингу<th>Выше лимита<th>Вне региона или без доставки<th>Без оценки<th>Запрос<th>Цена<th>Рейтинг<th>Доставка<th>Сортировка<th>Ошибки
    {''.join(out)}</table></html>"""


if __name__=="__main__":
    token="-".join(str(int(arg)) for arg in sys.argv[1:])
    base=json.loads((a.HOME/f"hour-{token}-baseline.json").read_text(encoding="utf8"))
    with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        data=matrix(db,base["groups"],base["start"])
    a.write(f"filters-{token}.json",a.dump(data))
    a.write(f"filters-{token}.html",render(data))
    print(data["summary"])
