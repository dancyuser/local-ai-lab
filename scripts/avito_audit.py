"""Break down a local Avito run without equating missing pages with a zero supply."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
import json
from statistics import median
from urllib.parse import parse_qsl, urlsplit

import avito_hourly as a



CATEGORIES = {"gpu":"Видеокарты","cpu":"Процессоры","board":"Материнские платы",
              "ram":"Оперативная память","bundle":"Комплекты","ssd":"SSD"}
MSK = timezone(timedelta(hours=3))


def local(value):
    return datetime.fromisoformat(value).astimezone(MSK).strftime("%d.%m %H:%M:%S") if value else "—"


def review(db, run, all_items=None):
    row = db.execute("SELECT * FROM scans WHERE run=?", (run,)).fetchone()
    plan = db.execute("SELECT config FROM plans WHERE run=?", (run,)).fetchone()
    if not plan:
        return
    cfg = json.loads(plan[0])
    log = json.loads(row["coverage"] or "{}")
    retry = log.get("_retry",{})
    groups = []
    if all_items is None:
        all_items = list(a.snapshot(db,run))
    for g in cfg["groups"]:
        k = g["id"]
        stat = log.get(k,{})
        items = [x for x in all_items if x["target"]==k]
        pages = db.execute("SELECT * FROM pages WHERE run=? AND target=? ORDER BY page",(run,k)).fetchall()
        records = sum((json.loads(p["rows_json"]) for p in pages),[])
        saved = {x["id"] for x in items}
        unique = set()
        counts = Counter()
        remote = []
        for raw in records:
            reasons = []
            try:
                card = a.card(raw,g,cfg,reasons)
            except ValueError:
                counts["invalid"]+=1
                continue
            lid = raw["url"].rsplit("_",1)[-1]
            if lid in saved:
                counts["duplicate" if lid in unique else "retained"]+=1
                unique.add(lid)
            elif not card:
                cause = reasons[0]
                counts[cause] += 1
                if cause=="region":
                    other = a.card(raw,dict(g,city_slug=None),cfg)
                    if other and a.price_matches(other["price"],cfg.get("filters",{})):
                        remote.append(other)
            elif not a.price_matches(card["price"],dict(parse_qsl(urlsplit(a.search(cfg,g)).query))):
                counts["price"]+=1
            else:
                counts["not_saved"]+=1
        prices = [o["price"] for x in items for o in x["offers"] if o["memory_verified"]]
        if k not in log:
            state = "в очереди" if row["status"] in ("running","waiting","manual") else "не проверено"
        elif stat.get("error"):
            state = "ошибка"
        elif not stat.get("pages"):
            state = "проверка доступа" if retry.get("manual") else "пауза" if retry else "нет ответа"
        elif not records:
            state = "пустая выдача"
        elif not items:
            state = "нет совпадений"
        elif not prices:
            state = "без подтверждённых цен"
        else:
            state = "есть цены"
        groups.append(dict(id=k,category=g.get("category"),query=g.get("query"),url=stat.get("url") or a.search(cfg,g),
                           state=state, at=pages[-1]["at"] if pages else None,
                           raw=len(records), saved=len(items), excluded=dict(counts),
                           matched_elsewhere=len(set(x["id"] for x in remote)),
                           details=sum(bool(x["detail_at"] and not x["stale"] and x.get("description")) for x in items),
                           recovered=sum(bool(x.get("recovered")) for x in items),
                           priced=len(prices),median=median(prices) if prices else None,
                           min=min(prices,default=None),max=max(prices,default=None),
                           unconfirmed=stat.get("unverified",[]),error=stat.get("error"),
                           items=items))
    return dict(run=run, started=row["started"], status=row["status"], retry=retry,
                interruptions=log.get("_interruptions",{}).get("events",[]),
                queries=len(groups), responses=sum(bool(log.get(g["id"],{}).get("pages")) for g in groups),
                distinct=len({x["id"] for x in all_items}), groups=groups)


def money(n):
    return f"{n:,}".replace(","," ")+" ₽" if n is not None else "—"


def render(data):
    def e(s):
        return escape(str(s if s is not None else "—"))
    out = ["""<!doctype html><html lang="ru"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Проверка выдачи · Local AI Lab</title>
    <style>
    *{box-sizing:border-box}body{font:15px/1.5 system-ui;color:#173040;background:#f4f6f6;margin:3vw}
    main{max-width:1500px;margin:auto}h1{font-size:clamp(24px,3vw,40px);margin:15px 0 0}
    nav{display:flex;gap:22px;flex-wrap:wrap}a,summary{color:#006762;cursor:pointer}
    th,td{padding:10px;border-bottom:1px solid #dae2e6;text-align:left;vertical-align:top}
    th{background:#14364b;color:white}table{width:100%;border-collapse:collapse;background:white}
    section{overflow:auto;margin:16px 0}td:first-child{min-width:190px}
    p{max-width:95ch}small{color:#55717e}strong{font-weight:650}
    input,select{font:inherit;padding:.58em;border:1px solid #a9bcc3;border-radius:6px;background:white}
    .warning{color:#8e4007}.stats{font-size:19px;color:#04645c}.sub{background:#e8f0f2}
    details{max-width:1000px;white-space:normal}summary{font-weight:550}
    .card{border-bottom:1px solid #ccd9df;padding:.5em;max-width:1060px}
    .card:last-child{border:0}pre{white-space:pre-wrap;overflow-wrap:anywhere}
    [hidden]{display:none}tr:hover{background:#f1f9f7}
    </style><main><nav><a href="index.html">Сводка цен</a><a href="kits.html">Комплекты</a><a href="archive.html">Архив</a></nav>"""]
    out.append(f"""<h1>Проверка выдачи · цикл № {data['run']}</h1>
      <small>Начало {local(data['started'])} МСК · {e(data['status'])}</small>
      <p class="stats">Получено страниц по {data['responses']} из {data['queries']} запросов ·
      {data['distinct']} уникальных объявлений</p>""")
    if data["retry"]:
        r = data["retry"]
        out.append('<p class="warning">'+("Ожидается ручная проверка в Chrome" if r.get("manual")
                   else "Повтор после ограничения · "+local(r["retry_at"])+" МСК")+"</p>")
    out.append("""<p>«Сохранено» включает кандидатов на проверку. «С описанием» учитывает свежие полные тексты.
      В расчёт цен попадают только распознанные позиции. Группы могут пересекаться.
      Суммы по группам не равны числу уникальных объявлений. Прочерк в выдаче означает отсутствие ответа.</p>
      <input type="search" id="query" placeholder="Поиск по группе или модели">
      <select id="filter"><option value="">Все группы</option><option value="yes">С ценами</option>
      <option value="no">Без цен</option><option value="empty">Без карточек</option></select>
      <span id="count"></span>""")
    for cat in dict.fromkeys(g["category"] for g in data["groups"]):
        groups = [g for g in data["groups"] if g["category"]==cat]
        out.append(f"""<section><h2>{e(CATEGORIES.get(cat,cat))} · {len(groups)}</h2>
            <table><thead><tr><th>Запрос</th><th>Выдача</th><th>Сохранено</th><th>С описанием</th>
            <th>Цен</th><th>Медиана</th><th>Результат</th></tr></thead>""")
        for g in groups:
            a.trusted(g["url"])
            flags = "yes" if g["priced"] else "no" if g["saved"] else "no empty"
            out.append(f"""<tbody data-flags="{flags}"><tr><td><a href="{e(g['url'])}" rel="noreferrer">{e(g["query"])}</a>
             <br><small>{e(g["id"])} · {local(g["at"])}</small></td>
             <td>{g["raw"] if g["at"] else '—'}</td><td>{g["saved"]}</td><td>{g["details"]}</td>
             <td>{g["priced"]}</td><td>{money(g["median"])}</td><td>{e(g["state"])}</td></tr>
             <tr class="sub"><td colspan=7><details><summary>Карточки и причины отсева</summary>""")
            labels = {"region":"регион","model":"модель","exclude":"стоп-слова","invalid":"разметка или адрес",
                      "price":"цена","duplicate":"дубли","not_saved":"не прошло фильтры"}
            out.append("<p>"+(" · ".join(f"{labels[k]} {v}" for k,v in g["excluded"].items() if k in labels) or "Других карточек нет")+
                       f' · Совпадений из других городов {g["matched_elsewhere"]} · Восстановлено {g["recovered"]}</p>')
            if g["unconfirmed"] or g["error"]:
                out.append('<p class="warning">'+e(g["error"] or "Не подтверждены параметры "+", ".join(g["unconfirmed"]))+"</p>")
            for x in g["items"]:
                a.canonical(x["url"])
                out.append(f"""<div class="card"><a href="{e(x["url"])}" rel="noreferrer">{e(x["title"])}</a>
                  · {money(x['price'])} в выдаче · {e(x["reason"])}
                  <br><small>Автор {e(x.get("author"))} · Рейтинг {e(x.get("rating"))} · Отзывов {e(x.get("reviews"))} · {e(x["review_grade"])} · {e(x["city"])} · {e(x.get("seller_issue") or "")}
                  · Упоминание количества {e(x.get("quantity_hint"))} · {e(x.get("published"))}</small>""")
                for offer in x["offers"]:
                    out.append(f'<br><strong>{money(offer["price"])}</strong> · {e(offer["source"])} · {e(offer["evidence"])}')
                if x.get("detail_at"):
                    out.append(f"""<details><summary>Описание и параметры от {local(x['detail_at'])}</summary>
                        <pre>{e(x.get("attributes"))}

{e(x.get("description"))}</pre></details>""")
                out.append("</div>")
            out.append("</details></td></tr></tbody>")
        out.append("</table></section>")
    out.append("""</main><script>
      function filter(){
        let n=0
        const words=document.querySelector("#query").value.toLowerCase().trim().split(/\\s+/)
        const value=document.querySelector("#filter").value
        for(const row of document.querySelectorAll("tbody")){
          row.hidden=!row.dataset.flags.includes(value)||!words.every(w=>row.textContent.toLowerCase().includes(w))
          if(!row.hidden)n++
        }
        for(const section of document.querySelectorAll("section"))
          section.hidden=!section.querySelector("tbody:not([hidden])")
        document.querySelector("#count").textContent="Групп "+n
      }
      document.addEventListener("input",filter)
      filter()</script></html>""")
    return "".join(out)


def save(db, run, write, items=None):
    data = review(db,run,items)
    if data:
        import avito_kits
        data["kits"] = avito_kits.save(db,run,write)
        write("coverage.html",render(data))
        write("coverage.json",a.dump(data))
    return data


if __name__=="__main__":
    db = a.database(a.HOME/"market.sqlite")
    run = db.execute("SELECT max(run) FROM plans").fetchone()[0]
    data = save(db,run,a.write)
    if data:
        print(data["run"],data["status"],data["responses"],data["queries"],data["distinct"])
