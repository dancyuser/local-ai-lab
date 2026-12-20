"""Count actual, filter-checked pages for one revision, independently of old cursors."""
from collections import defaultdict
from datetime import datetime, timedelta
from contextlib import closing
from html import escape
from urllib.parse import urlsplit
import json
import re
import sqlite3

import avito_hourly as a

TERMINAL = {"empty","last","single","no-next"}


def valid(x, path, rf, n):
    fields=x.get("evidence",{})
    controls=x.get("controls",{})
    required=["q","s","pmax","f"]+(["d"] if rf else [])
    if (not x.get("accepted") or x.get("missing") or x.get("path")!=path or x.get("actual")!=n
            or x.get("state") not in TERMINAL | {"next","probe"}
            or (not rf and controls.get("d"))):
        return False
    if any(not fields.get(k) or (fields[k]=="control" and not controls.get(k)) for k in required):
        return False
    counts=x.get("counts",{})
    if sum(counts.get(k,0) for k in ("low","scope","price","malformed","passed"))!=x.get("rows"):
        return False
    return fields["f"]=="control" or (fields["f"]=="local" and
            x.get("excluded_rating")==counts.get("low",0))


def inspect(db,groups,revision):
    from avito_stream import query
    paths={(g["id"],rf):re.sub(r"-ASg[^/]+$","",urlsplit(query(g,rf)["url"]).path)
           for g in groups if g.get("enabled",True) for rf in (0,1)}
    starts={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='page_restarts'").fetchone():
        starts={(k,rf):v for k,rf,v in db.execute("SELECT target,rf,max(after_event) FROM page_restarts GROUP BY target,rf")}
    events={(r["run"],r["target"],r["rf"],r["requested"],r["at"]):r
            for r in db.execute("SELECT rowid,* FROM page_events WHERE actual=requested ORDER BY rowid")
            if r["rowid"]>starts.get((r["target"],r["rf"]),0)}
    evidence=defaultdict(dict)
    for r in db.execute("""SELECT * FROM filter_checks WHERE json_extract(report,'$.version')=?
                           AND json_extract(report,'$.accepted')=1 ORDER BY rowid""",(revision,)):
        key=r["target"],r["rf"]
        n=r["page"]
        x=json.loads(r["report"])
        if key not in paths or not valid(x,paths[key],key[1],n):
            continue
        event=events.get((r["run"],*key,n,x.get("event_at",r["at"])))
        # Prior versions timestamped the event after the filter check, sometimes
        # crossing a second boundary in the same page transaction.
        if not event and "event_at" not in x:
            following=(datetime.fromisoformat(r["at"])+timedelta(seconds=1)).isoformat()
            event=events.get((r["run"],*key,n,following))
        if not event or event["state"]!=x["state"] or event["rows"]!=x["rows"]:
            continue
        evidence[key][n]=dict(page=n,at=event["at"],state=event["state"],last=event["last"],
                              signature=event["signature"],rows=x["rows"],rating=x["evidence"]["f"],
                              passed=x.get("counts",{}).get("passed",0))
    # A redirect is not a visited page. Record the distinct case where the
    # site has stopped offering a next link on multiple independent visits.
    ends=defaultdict(set)
    for r in db.execute("""SELECT f.run,f.target,f.rf,f.report FROM filter_checks f
            JOIN recoveries r ON r.run=f.run AND r.target=f.target AND r.rf=f.rf AND r.n=f.page
            WHERE f.page=2 AND r.previous=1 AND r.pager='no-navigation'
              AND r.result='error' AND json_extract(f.report,'$.version')=?
              AND json_extract(f.report,'$.reason')='filters unconfirmed: p'
              AND EXISTS(SELECT 1 FROM page_events e WHERE e.run=f.run AND e.target=f.target
              AND e.rf=f.rf AND e.requested=1 AND e.actual=1 AND e.state='probe'
              AND e.pager='no-navigation' AND e.rows=50 AND e.at<=f.at)
              AND NOT EXISTS(SELECT 1 FROM page_events e WHERE e.target=f.target AND e.rf=f.rf
              AND e.at>f.at AND ((e.requested=1 AND e.state='next') OR
              (e.requested=2 AND e.actual=2 AND e.state NOT IN ('error','gap'))))""",(revision,)):
        x=json.loads(r["report"])
        key=r["target"],r["rf"]
        if (x.get("missing")==["p"] and "p" not in x.get("keys",[]) and x.get("path")==paths.get(key)
                and all(x.get("evidence",{}).get(k) for k in (["q","f","s","pmax"]+(["d"] if key[1] else [])))):
            ends[key].add(r["run"])
    items=[]
    for (target,rf),path in paths.items():
        pages=evidence[target,rf]
        chain=[]
        signatures=set()
        n=1
        while n in pages:
            row=pages[n]
            if row["rows"] and row["signature"] in signatures:
                break
            signatures.add(row["signature"])
            chain.append(row)
            if row["state"] in TERMINAL:
                n=0
                break
            n+=1
        redirects=len(ends[target,rf]) if n==2 and chain[0]["state"]=="probe" else 0
        items.append(dict(target=target,rf=rf,next=n,chain=chain,redirects=redirects,
                          beyond=sorted(i for i in pages if n and i>n),
                          duplicate=bool(n and n in pages)))
    return items


def repair(db,items):
    """Rewind skipped pages only. Never advance or declare completion here."""
    changed=[]
    for item in items:
        n=item["next"]
        if n<2:
            continue
        key=item["target"],item["rf"]
        prev=item["chain"][-1]
        if db.execute("""UPDATE crawl SET next=?,signature=?,touched=0 WHERE target=? AND rf=?
                      AND (next>? OR next=0)""",(n,prev["signature"],*key,n)).rowcount:
            db.execute("""UPDATE walk SET depth=?,href=NULL,state=?,updated=?
                       WHERE target=? AND rf=?""",(n-1,prev["state"],a.now(),*key))
            changed.append((*key,n))
    return changed


def pending(db,items,run):
    """Prioritize unfinished filtered routes over a second traversal of completed ones."""
    needed={(i["target"],i["rf"]):i for i in items if i["next"]>1}
    if not needed:
        return None
    for row in db.execute("""SELECT c.*,w.state FROM crawl c JOIN walk w USING(target,rf)
           WHERE c.next>1 AND NOT EXISTS(SELECT 1 FROM recoveries r
              WHERE r.run=? AND r.target=c.target AND r.rf=c.rf AND r.n=c.next)
           ORDER BY w.state='gap' DESC,c.touched,c.rowid""",(run,)):
        item=needed.get((row["target"],row["rf"]))
        if item and row["next"]<=item["next"]:
            return row


def peer(db,items,task):
    """Fill the second search slot only from unfinished routes."""
    needed={(i["target"],i["rf"]):i["next"] for i in items if i["next"]>1}
    for row in db.execute("""SELECT c.* FROM crawl c JOIN walk w USING(target,rf)
            WHERE c.next>1 AND w.state!='gap' AND NOT (c.target=? AND c.rf=?)
            ORDER BY c.target=? DESC,c.touched,c.rowid""",(task["target"],task["rf"],task["target"])):
        if row["next"]<=needed.get((row["target"],row["rf"]),0):
            return row


def short_redirects(db,revision,i):
    if i["next"]<3:
        return 0
    last=i["chain"][-1]
    n=i["next"]
    if last["last"]!=n or not 0<last["rows"]<50 or last["state"]!="next":
        return 0
    return db.execute("""SELECT count(DISTINCT r.run) FROM recoveries r
          JOIN filter_checks f ON f.run=r.run AND f.target=r.target AND f.rf=r.rf AND f.page=r.n
          JOIN page_events e ON e.run=r.run AND e.target=r.target AND e.rf=r.rf AND e.requested=r.n-1
          WHERE r.target=? AND r.rf=? AND r.n=? AND r.pager='link' AND r.result='error'
          AND e.actual=r.n-1 AND e.last=r.n AND e.rows BETWEEN 1 AND 49 AND e.state='next'
          AND json_extract(f.report,'$.version')=?
          AND json_extract(f.report,'$.reason') IN ('filters unconfirmed: p','filters unconfirmed: p,f')
          AND NOT EXISTS (SELECT 1 FROM json_each(f.report,'$.keys') WHERE value='p')""",
          (i["target"],i["rf"],n,revision)).fetchone()[0]


def report(db,cfg):
    revision=cfg["audit_revision"]
    items=inspect(db,cfg["groups"],revision)
    for i in items:
        i["short_redirects"]=short_redirects(db,revision,i)
    summary=dict(short_redirects=sum(i["short_redirects"]>=2 for i in items),at=a.now(),revision=revision,finished=sum(not i["next"] for i in items),
                 no_link=sum(i["redirects"]>=2 for i in items),routes=len(items),pages=sum(len(i["chain"]) for i in items),
                 extra=sum(len(i["beyond"]) for i in items))
    from avito_flow import coverage
    from avito_coverage_audit import summarize
    audit=summarize(db,items,revision,coverage(db))
    summary.update(status=audit["status"],oldest_page=audit["oldest_page"],
                   historical_finished=audit["historical_finished"],
                   routes_with_local_rating=audit["routes_with_local_rating"])
    a.write("coverage-audit.json",a.dump(audit))
    rows=[]
    labels={"explicit":"явный конец","inferred":"косвенный конец","incomplete":"не завершён"}
    for i,info in zip(items,audit["items"]):
        i["audit"]=info
        check=info.get("last_check_required_page") or {}
        why=check.get("reason") or (info["reason"] if i["next"] else "")
        chain=i["chain"]
        end=chain[-1]["state"] if chain else ""
        if i["redirects"]>=2:
            end=f"Нет ссылки, возвратов в разных циклах — {i['redirects']}"
        if i["short_redirects"]>=2:
            end=f"Ссылка есть, возвратов в разных циклах — {i['short_redirects']}"
        region="РФ" if i["rf"] else "СПб"
        rows.append(f"""<tr><td>{escape(i['target'])}<td>{region}<td>{len(chain)}
        <td>{i['next'] or 'Готово'}<td>{end}<td>{', '.join(map(str,i['beyond']))}
        <td>{'повтор' if i['duplicate'] else ''}<td>{labels[info['status']]}<td>{escape(why)}
        <td>{info['rating_local_pages']}<td>{info['oldest_age_hours'] if chain else '—'}
        <td>{escape(info['newest'] or '—')}<td>{escape(info['history_ended'] or '—')}""")
    a.write("sweep.json",a.dump(dict(summary=summary,items=items)))
    a.write("sweep.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · полный обход</title><style>body{{font:16px system-ui;margin:4%;color:#173852}}
    td,th{{padding:7px;text-align:left}}th{{position:sticky;top:0;background:#183852;color:white}}
    tr:nth-child(even){{background:#eef5f7}}</style>
    <h1>Полный обход · фильтры {revision}</h1><p>Завершено {summary['finished']} из {len(items)}.
    Явный конец у {summary['status'].get('explicit',0)}, косвенный у {summary['status'].get('inferred',0)}.
    Локальная проверка рейтинга применялась на {summary['routes_with_local_rating']} направлениях.
    Без ссылки на продолжение с повторным возвратом к началу — {summary['no_link']}. Возврат по ссылке после короткой страницы — {summary['short_redirects']}. Подтверждено подряд с начала выдачи {summary['pages']} страниц. Обновлено {summary['at']} UTC.</p>
    <p>Учитывается последняя успешная проверка каждого номера после последнего перезапуска маршрута. Страницы после пропуска
    и повторяющиеся наборы объявлений не засчитываются до устранения разрыва.</p>
    <table><tr><th>Запрос<th>Регион<th>Прочитано подряд<th>Следующая<th>Навигация<th>После пропуска<th>Повтор<th>Подтверждение<th>Причина<th>Страниц с локальной проверкой рейтинга<th>Возраст старейшей страницы, ч<th>Свежая страница UTC<th>Последнее завершение по журналу UTC
    {''.join(rows)}</table></html>""")
    return summary


if __name__=="__main__":
    cfg=json.loads((a.HOME/"config.json").read_text(encoding="utf-8-sig"))
    with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        print(report(db,cfg))
