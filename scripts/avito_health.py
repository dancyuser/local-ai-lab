"""Private audit of filter evidence, errors, and next-cycle candidates."""
from collections import Counter
from html import escape
import json
import avito_hourly as a

REASON = {"listing unavailable":"Явная отметка о снятии или продаже",
          "listing incomplete":"Страница не догрузилась",
          "listing empty fields":"Поля объявления пусты",
          "listing unknown layout":"Структура не распознана",
          "listing redirected":"Изменился ID",
          "listing id":"Нет ID на конечной странице",
          "missing description and specifications":"Нет описания и характеристик, причина неизвестна"}
LABELS = {"pmax":"цена", "f":"рейтинг", "q":"запрос", "d":"доставка", "p":"страница",
          "s":"сортировка", "route":"регион или категория"}


def health(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    checks=[]
    if "filter_checks" in tables:
        for row in db.execute("SELECT * FROM filter_checks ORDER BY rowid DESC LIMIT 500"):
            item=dict(row)
            evidence=json.loads(item.pop("report"))
            if evidence.get("evidence",{}).get("f")=="url":
                item["verified"]=0
                evidence["evidence"]["f"]="url_only"
            item.update(excluded_rating=evidence.get("excluded_rating",0),missing=evidence.get("missing",[]),evidence=evidence.get("evidence",{}),
                        attempts=evidence.get("attempts",[]))
            checks.append(item)
    errors={}
    for row in db.execute("SELECT run,coverage FROM scans ORDER BY run"):
        for lid,msg in json.loads(row["coverage"]).get("_details",{}).get("errors",{}).items():
            errors[lid]=(row["run"],msg)
    if "read_failures" in tables:
        for lid,run,reason in db.execute("SELECT id,run,reason FROM read_failures ORDER BY run"):
            errors[lid]=(run,reason)
    failures=[]
    for row in db.execute("""SELECT i.id,i.raw,i.failed FROM inbox i JOIN qualified q USING(id)
            WHERE i.failed<>0 ORDER BY i.failed DESC"""):
        run,msg=errors.get(row["id"],(row["failed"],""))
        failures.append(dict(id=row["id"],run=run,title=json.loads(row["raw"]).get("title",""),
                             reason=REASON.get(msg,"Прочая ошибка чтения")))
    removed=sum(reason=="listing unavailable" for _,reason in errors.values())
    counts=Counter(r["reason"] for r in failures)
    summary=dict(at=a.now(),checked=len(checks),local=sum("local" in r["evidence"].values() for r in checks),verified=sum(r["verified"] for r in checks),
                 restored=sum(bool(r["attempts"] and r["verified"]) for r in checks),
                 pending=len(failures),removed=removed,errors=dict(counts))
    a.write("collector-health.json",a.dump(dict(summary,checks=checks,failures=failures)))
    def evidence(x):
        if "url_only" in x["evidence"].values():
            return "Рейтинг только в URL, применение не подтверждено"
        if "local" in x["evidence"].values():
            return f"Локальный отбор от 4,7. Пропущено строк по рейтингу {x['excluded_rating']}"
        if not x["verified"]:
            return "Не подтверждено · "+(", ".join(LABELS.get(k,k) for k in x["missing"]) or "нет ответа")
        return ("Восстановлено" if x["attempts"] else "Подтверждено")+" · "+", ".join(
            LABELS.get(k,k)+" ("+{"url":"URL","control":"поле","path":"путь"}.get(v,"?")+")"
            for k,v in x["evidence"].items())
    rows="".join(f"<tr><td>{escape(x['at'])}<td>{escape(x['target'])}<td>{'РФ' if x['rf'] else 'СПб'}"
                 f"<td>{x['page']}<td>{escape(evidence(x))}" for x in checks)
    problems="".join(f"<tr><td>{escape(x['id'])}<td>{escape(x['title'] or '')}<td>{escape(x['reason'])}" for x in failures)
    a.write("collector-health.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · фильтры и ошибки</title><style>body{{margin:3%;font:16px/1.5 system-ui;color:#163855}}
    th,td{{padding:8px;text-align:left}}th{{background:#164963;color:white;position:sticky;top:0}}
    tr:nth-child(even){{background:#eff5f6}}</style><h1>Контроль фильтров</h1>
    <p>{summary['at']} · подтверждено {summary['verified']} из {len(checks)} последних проверок,
    из них восстановлено {summary['restored']}. Локальный отбор рейтинга у {summary['local']}. <a href="#errors">Ошибки карточек</a></p>
    <table><tr><th>UTC<th>Запрос<th>Регион<th>Стр.<th>Условия{rows}</table>
    <h2 id="errors">Ошибки карточек</h2><p>В очереди {len(failures)}. Отметка о снятии или продаже
    в последней ошибке у {removed}. Ошибки старой версии без отдельного признака остаются неразобранными.</p>
    <table><tr><th>ID<th>Название<th>Причина{problems}</table></html>""")
    return summary


def prepare(db,run):
    from avito_queue import schedule
    pos=json.loads(db.execute("SELECT coverage FROM scans WHERE run=?",(run,)).fetchone()[0]).get("_queue_position",0)%20
    jobs=schedule(db,run+1,pos,20)
    routes=[dict(r) for r in db.execute("""SELECT target,rf,next,head FROM crawl
                 ORDER BY head LIMIT 12""")]
    data=dict(at=a.now(),after=run,position=pos,heads=routes,candidates=[
        {k:r[k] for k in ("id","slot","category","price")} for r in jobs])
    a.write("next-cycle.json",a.dump(data))
    return data
