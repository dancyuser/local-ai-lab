"""Persistent, fair Avito work scheduling and independently auditable page visits."""
from collections import Counter
from functools import lru_cache
import re
from datetime import datetime
from html import escape
import json
from urllib.parse import urlsplit,parse_qsl,urlencode
import time

import avito_hourly as a

LABELS={"ram":"ОЗУ","cpu":"Процессоры","ssd":"SSD","board":"Платы","bundle":"Комплекты","gpu":"Видеокарты","other":"Без группы",
        "psu":"Блоки питания","cooling":"Охлаждение","case":"Корпуса"}


def local(raw):
    return urlsplit(raw.get("url") or "").path.split("/")[1:2]==["sankt-peterburg"]


def accepts(raw,rf,missing):
    if not rf:
        return local(raw)
    return not local(raw) and raw.get("delivery") is not False and (
        "d" not in missing or raw.get("delivery") is True)


def unscoped(db):
    return db.execute("""SELECT count(*) FROM inbox i WHERE (checked=0 OR failed<>0)
      AND NOT EXISTS(SELECT 1 FROM qualified q WHERE q.id=i.id)""").fetchone()[0]


def eligible_count(db):
    return db.execute("SELECT count(*) FROM qualified").fetchone()[0]


def pending(db):
    return db.execute("SELECT count(*) FROM inbox JOIN qualified USING(id) WHERE checked=0 OR failed<>0").fetchone()[0]


def register(db,lid,item):
    lane=item.get("category") or "other"
    if lane not in LABELS:
        lane="other"
    db.execute("INSERT OR REPLACE INTO lanes VALUES(?,?,?)",(lid,lane,item.get("target") or "other"))


def prepare(db,groups,run,log):
    from avito_stream import classify
    db.executescript("""
    CREATE TABLE IF NOT EXISTS page_restarts(target TEXT,rf INTEGER,run INTEGER,after_event INTEGER,
        reason TEXT,PRIMARY KEY(target,rf,run));
    CREATE TABLE IF NOT EXISTS recoveries(run INTEGER,target TEXT,rf INTEGER,n INTEGER,at TEXT,
        previous INTEGER,pager TEXT,via TEXT,result TEXT,PRIMARY KEY(run,target,rf,n));
    CREATE TABLE IF NOT EXISTS qualified(id TEXT PRIMARY KEY, origin TEXT, since TEXT);
    CREATE TABLE IF NOT EXISTS parse_delays(id TEXT PRIMARY KEY,until REAL);
    CREATE TABLE IF NOT EXISTS flow_settings(name TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS lanes(id TEXT PRIMARY KEY,category TEXT,target TEXT);
    CREATE TABLE IF NOT EXISTS turns(category TEXT,target TEXT,turn INTEGER,PRIMARY KEY(category,target));
    CREATE TABLE IF NOT EXISTS walk(target TEXT,rf INTEGER,depth INTEGER,href TEXT,
       state TEXT,updated TEXT,PRIMARY KEY(target,rf));
    CREATE TABLE IF NOT EXISTS page_events(run INTEGER,at TEXT,target TEXT,rf INTEGER,
       requested INTEGER,actual INTEGER,pager TEXT,state TEXT,signature TEXT,rows INTEGER,added INTEGER,
       missing TEXT,last INTEGER);
    CREATE INDEX IF NOT EXISTS event_target ON page_events(target,rf,requested);
    CREATE TABLE IF NOT EXISTS flow_events(run INTEGER,at TEXT,kind TEXT,lane TEXT,
       task TEXT,backlog INTEGER,total INTEGER,result TEXT);
    """)
    with db:
        # Backfill only consecutive failed reads, with the original failure time.
        if not db.execute("SELECT 1 FROM flow_settings WHERE name='parse_delays'").fetchone():
            db.execute("""INSERT OR IGNORE INTO parse_delays
                WITH recent AS (SELECT task,result,at,row_number() OVER(PARTITION BY task ORDER BY rowid DESC) seq
                FROM flow_events WHERE kind='detail')
                SELECT task,unixepoch(max(recent.at))+86400 FROM recent JOIN inbox ON id=task
                WHERE seq<=2 AND failed<>0 GROUP BY task HAVING sum(result='error')=2""")
            db.execute("INSERT INTO flow_settings VALUES('parse_delays','1')")
        if not db.execute("SELECT 1 FROM flow_settings WHERE name='geo'").fetchone():
            for row in db.execute("SELECT id,raw,at FROM inbox"):
                if local(json.loads(row["raw"])):
                    db.execute("INSERT OR IGNORE INTO qualified VALUES(?,?,?)",(row["id"],"spb",row["at"]))
            for page in db.execute("SELECT * FROM pages WHERE page<0 ORDER BY at"):
                lost=set(json.loads(page["missing"]))
                if "p" in lost or str(json.loads(page["config"]).get("filters",{}).get("d"))!="1":
                    continue
                for raw in json.loads(page["rows_json"]):
                    if accepts(raw,True,lost):
                        lid=raw["url"].rsplit("_",1)[-1]
                        db.execute("INSERT OR IGNORE INTO qualified SELECT id,'rf',? FROM inbox WHERE id=?",(page["at"],lid))
            db.execute("INSERT INTO flow_settings VALUES('geo','1')")
        # A link that twice returned the first page after a short final block may
        # change next hour. Preserve the gap and rebuild from a real new head.
        for record in db.execute("""SELECT c.target,c.rf,c.next FROM crawl c JOIN walk w USING(target,rf)
                JOIN recoveries r ON r.target=c.target AND r.rf=c.rf AND r.n=c.next
                WHERE w.state='gap' AND r.run<? GROUP BY c.target,c.rf""",(run,)).fetchall():
            key,rf,n=record
            reason=boundary(db,key,rf,n)
            if not reason:
                continue
            db.execute("INSERT OR IGNORE INTO page_restarts SELECT ?,?,?,max(rowid),? FROM page_events",
                       (key,rf,run,reason))
            db.execute("UPDATE crawl SET next=0,signature=NULL,head=0 WHERE target=? AND rf=?",(key,rf))
            db.execute("UPDATE walk SET state='revisit',href=NULL WHERE target=? AND rf=?",(key,rf))
        # A new audit begins at page 1. Original pages and inspection records stay intact.
        for g in groups:
            for rf in (0,1):
                cur=db.execute("INSERT OR IGNORE INTO walk VALUES(?,?,0,NULL,'new',NULL)",(g["id"],rf))
                if cur.rowcount:
                    db.execute("UPDATE crawl SET next=0,head=0,touched=0,signature=NULL WHERE target=? AND rf=?",(g["id"],rf))
        for row in db.execute("SELECT id,raw FROM inbox WHERE id NOT IN (SELECT id FROM lanes)"):
            try:
                item=classify(json.loads(row["raw"]),groups)
            except ValueError:
                item=None
            register(db,row["id"],item or {})
        if "_flow" in log and "deferred" not in log["_flow"]:
            log["_flow_before_geo"]=log.pop("_flow")
        if "_flow" not in log:
            log["_flow"]={"start":a.now(),"pending":pending(db),"deferred":unscoped(db),"total":eligible_count(db)}
        db.execute("UPDATE scans SET coverage=? WHERE run=?",(a.dump(log),run))


def queue_mode(position):
    return ("fresh","price","fresh","price","backlog")[position%5]


@lru_cache(maxsize=30000)
def freshness(published, observed, since):
    """Estimate a relative Avito label at observation, never at queue selection."""
    def stamp(value):
        try:
            return datetime.fromisoformat(value).timestamp()
        except (ValueError,TypeError,OverflowError,OSError):
            return 0
    from avito_dates import publication
    exact=publication(published,observed)
    if exact.get("published_at"):
        return stamp(exact["published_at"])
    first=stamp(since)
    seen=stamp(observed)
    label=str(published or "").strip().lower()
    if not seen:
        return first
    match=re.fullmatch(r"(\d{1,5})\s+(минут\w*|мин\.?|час\w*|день|дня|дней|недел\w*|месяц\w*)\s+назад",label)
    if match:
        unit=match[2]
        seconds=next(v for k,v in (("мин",60),("час",3600),("д",86400),("нед",604800),("мес",2592000)) if unit.startswith(k))
        return min(first or seen,seen-int(match[1])*seconds)
    if label.startswith("вчера"):
        return min(first or seen,seen-86400)
    return first if since is not None else None


def pick(db,run,first=None,gpu_first=False,mode="backlog"):
    db.create_function("freshness",3,freshness,deterministic=True)
    # Unseen first. Fair across categories, then targets, then oldest listing.
    prior=first if isinstance(first,list) else ([first] if first else [])
    exclude=a.dump([x["id"] for x in prior])
    categories=a.dump([x["category"] for x in prior])
    return db.execute("""WITH last AS (SELECT category,max(turn) turn FROM turns GROUP BY category)
        SELECT i.*,l.category,l.target FROM inbox i JOIN lanes l USING(id) JOIN qualified USING(id)
        LEFT JOIN last c ON c.category=l.category
        LEFT JOIN turns t ON t.category=l.category AND t.target=l.target
        WHERE (i.checked=0 OR i.failed<>0 OR i.checked<?) AND i.failed<>? AND i.id NOT IN (SELECT value FROM json_each(?))
          AND NOT EXISTS(SELECT 1 FROM details d WHERE d.run=? AND d.id=i.id)
          AND NOT EXISTS(SELECT 1 FROM parse_delays p WHERE p.id=i.id AND p.until>unixepoch())
        ORDER BY CASE WHEN i.checked=0 OR i.failed<>0 THEN 0 ELSE 1 END,
          CASE WHEN ?<>'backlog' AND i.failed<>0 THEN 1 ELSE 0 END,
          CASE WHEN ? AND l.category='gpu' THEN 0 ELSE 1 END,
          l.category IN (SELECT value FROM json_each(?)),coalesce(c.turn,0),CASE l.category WHEN 'other' THEN 1 ELSE 0 END,
          coalesce(t.turn,0),i.failed<>0,
          CASE WHEN ?='price' THEN CASE WHEN CAST(json_extract(i.raw,'$.price') AS INTEGER)>0
             THEN CAST(json_extract(i.raw,'$.price') AS INTEGER) ELSE 2147483647 END END,
          CASE WHEN ? IN ('fresh','price') THEN coalesce(
              (SELECT freshness(json_extract(d.data,'$.published'),d.at,NULL) FROM details d
               WHERE d.id=i.id AND json_extract(d.data,'$.published') IS NOT NULL ORDER BY d.run DESC LIMIT 1),
              freshness(json_extract(i.raw,'$.published'),i.at,qualified.since)) END DESC,
          i.checked,i.rowid LIMIT 1""",
        (time.time()-86400,run,exclude,run,mode,gpu_first,categories,mode,mode)).fetchone()


def mark_turn(db,job):
    db.execute("""INSERT OR REPLACE INTO turns SELECT ?,?,coalesce(max(turn),0)+1 FROM turns""",
               (job["category"],job["target"]))


def resume_duplicate(db,run,key,rf):
    """Advance past a confirmed duplicate result set, without modifying raw page evidence."""
    cursor=db.execute("""SELECT c.next,c.signature,w.depth,w.state FROM crawl c JOIN walk w USING(target,rf)
                         WHERE c.target=? AND c.rf=?""",(key,rf)).fetchone()
    if not cursor or cursor["state"]!="gap" or cursor["next"]!=cursor["depth"]+1:
        return False
    n=cursor["next"]
    rows=db.execute("""SELECT rowid,* FROM page_events WHERE run=? AND target=? AND rf=? AND requested=?
                       ORDER BY rowid DESC LIMIT 2""",(run,key,rf,n)).fetchall()
    if n<2 or len(rows)!=2 or any(r["state"]!="gap" or r["actual"]!=n or r["rows"]<1 or
        r["signature"]!=cursor["signature"] or "p" in json.loads(r["missing"]) or
        r["pager"] not in ("link","last") or r["pager"]!=rows[0]["pager"] or
        (r["pager"]=="link" and (r["last"] or 0)<=n) for r in rows):
        return False
    retried=db.execute("""SELECT previous,result FROM recoveries WHERE run=? AND target=? AND rf=? AND n=?""",
                       (run,key,rf,n)).fetchone()
    if not retried or retried["previous"]!=n-1 or retried["result"]!="gap":
        return False
    more=rows[0]["pager"]=="link"
    db.execute("""CREATE TABLE IF NOT EXISTS duplicate_pages(event_id INTEGER PRIMARY KEY,prior_event INTEGER,
                   run INTEGER,target TEXT,rf INTEGER,n INTEGER,decision TEXT,at TEXT)""")
    changed=db.execute("""UPDATE crawl SET next=? WHERE target=? AND rf=? AND next=? AND signature=?""",
                    (n+1 if more else 0,key,rf,n,cursor["signature"])).rowcount
    if not changed:
        return False
    state="next" if more else "last"
    db.execute("INSERT INTO duplicate_pages VALUES(?,?,?,?,?,?,?,?)",
               (rows[0]["rowid"],rows[1]["rowid"],run,key,rf,n,state,a.now()))
    db.execute("UPDATE walk SET depth=?,state=?,href=NULL,updated=? WHERE target=? AND rf=?",
               (n,state,a.now(),key,rf))
    return True


def _restart(chain):
    if chain["completed"]:
        chain.update(previous_completed=chain["completed"],previous_ended=chain["ended"])
    chain.update(completed=0,ended=None,terminal=None,blocked=None,revisited=True,duplicate_pages=[])


def coverage(db):
    """Reconstruct contiguous chains across runs. A refreshed head cannot close a pending tail."""
    progress={}
    starts={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='page_restarts'").fetchone():
        starts={(k,rf):v for k,rf,v in db.execute("SELECT target,rf,max(after_event) FROM page_restarts GROUP BY target,rf")}
    duplicates={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='duplicate_pages'").fetchone():
        duplicates=dict(db.execute("SELECT event_id,decision FROM duplicate_pages"))
    for e in db.execute("SELECT rowid,* FROM page_events ORDER BY rowid"):
        if e["rowid"] in duplicates:
            e=dict(e,state=duplicates[e["rowid"]])
        key=e["target"],e["rf"]
        x=progress.setdefault(key,dict(depth=0,completed=0,ended=None,blocked=None))
        n=e["requested"]
        if key in starts and e["rowid"]>starts[key]:
            _restart(x)
            x["depth"]=0
            del starts[key]
        if e["rowid"] in duplicates:
            x.setdefault("duplicate_pages",[]).append(n)
        if e["state"]=="verified-last" and n==x["depth"] and e["actual"]==n:
            x.update(depth=0,completed=n,ended=e["at"],blocked=None,terminal="last")
            continue
        if n==1 and x["depth"]:
            continue
        if n!=x["depth"]+1:
            continue
        if e["actual"]!=n or e["state"] in ("gap","error"):
            x["blocked"]=n
            continue
        x.update(depth=n,blocked=None)
        if e["state"] in ("empty","last","single","no-next"):
            x.update(depth=0,completed=n,ended=e["at"],terminal=e["state"])
    # A restart already invalidates the old result before the next page arrives.
    # Keep the last depth available for cursor diagnostics until that event.
    for key in starts.keys() & progress.keys():
        _restart(progress[key])
        progress[key]["awaiting_head"]=True
    return progress


def boundary(db,key,rf,n):
    """Describe a repeated terminal redirect without claiming to have read page n."""
    retry=db.execute("""SELECT * FROM recoveries WHERE target=? AND rf=? AND n=?
                        ORDER BY rowid DESC LIMIT 1""",(key,rf,n)).fetchone()
    if not retry or retry["result"]!="gap" or retry["previous"]!=n-1:
        return None
    attempts=db.execute("""SELECT * FROM page_events WHERE target=? AND rf=? AND requested=?
                           AND state!='error' ORDER BY rowid DESC LIMIT 2""",(key,rf,n)).fetchall()
    if len(attempts)!=2 or attempts[0]["run"]!=retry["run"] or any(e["state"]!="gap" or "p" not in json.loads(e["missing"])
                               or e["actual"] not in (1,None) for e in attempts):
        return None
    prev=db.execute("""SELECT * FROM page_events WHERE target=? AND rf=? AND requested=?
                      AND actual=requested AND state IN ('next','probe') ORDER BY rowid DESC LIMIT 1""",
                    (key,rf,n-1)).fetchone()
    if not prev or any(e["at"]<prev["at"] for e in attempts):
        return None
    if (n==2 and retry["pager"]=="no-navigation" and attempts[0]["pager"]=="no-navigation"
            and attempts[0]["rows"]<=50 and (prev["last"] or 1)<=2):
        return "navigation-disappeared"
    if (retry["via"]=="displayed" and prev["last"]==n and 0<prev["rows"]<50
            and all(e["actual"]==1 and (e["last"] or 1)<=n for e in attempts)):
        return "short-page-redirect"
    return None


def audit(db):
    chains=coverage(db)
    records=[]
    for r in db.execute("""SELECT w.*,c.next FROM walk w JOIN crawl c USING(target,rf)
                            ORDER BY w.target,w.rf"""):
        k,rf=r["target"],r["rf"]
        x=chains.get((k,rf),{})
        issue=boundary(db,k,rf,r["next"]) if r["state"]=="gap" else None
        state=issue or r["state"]
        records.append(dict(target=k,rf=rf,depth=r["depth"],state=state,duplicates=x.get("duplicate_pages",[]),
                            attempted=r["next"] if r["state"]=="gap" else None,
                            last_completed=x.get("completed") or None,
                            previous_terminal=x.get("terminal"),updated=r["updated"]))
    return records


def audit_report(db,write):
    records=audit(db)
    names={"revisit":"повтор с первой страницы","next":"продолжается","probe":"проверяется следующая","new":"ожидает",
           "last":"последняя по навигации","single":"одна, навигации нет","no-next":"нет навигации",
           "empty":"пусто","gap":"пропуск, требуется повтор",
           "navigation-disappeared":"при повторе нет навигации",
           "short-page-redirect":"после короткой страницы два возврата на первую"}
    report=dict(at=a.now(),states=dict(Counter(x["state"] for x in records)),directions=records)
    write("page-audit.json",a.dump(report))
    head=f"""<!doctype html><html lang=ru><meta charset=utf-8><title>Проверка переходов Авито</title>
    <style>body{{font:16px/1.5 system-ui;margin:4%;background:#f4f7fa;color:#153754}}
    table{{border-collapse:collapse;width:100%;background:white}}th,td{{text-align:left;padding:8px;border-bottom:1px solid #dde}}
    th{{background:#153754;color:white;position:sticky;top:0}}b{{color:#a43c0e}}</style>
    <a href="live.html">Очередь</a> · <a href="page-audit.json">Данные JSON</a>
    <h1>Переходы по {len(records)} направлениям</h1><p>Снимок {report['at']} UTC.
    В столбце «Прочитано» указаны только страницы с подтверждённым номером.
    Возврат к началу не доказывает, что скрытых результатов нет. Такие адреса проверяются повторно в следующем цикле.</p>"""
    content=[head,"<table><tr><th>Запрос<th>Регион<th>Прочитано<th>Не открылось<th>Наблюдение"]
    for r in records:
        n=r["depth"]
        span="—" if not n else "1" if n==1 else f"1–{n}"
        if r["duplicates"]:
            span+=" · повторы ID на стр. "+", ".join(map(str,r["duplicates"]))
        content.append(f"""<tr><td>{escape(r['target'])}<td>{'РФ' if r['rf'] else 'СПб'}<td>{span}
            <td><b>{r['attempted'] or '—'}</b><td>{escape(names.get(r['state'],r['state']))}""")
    write("page-audit.html","".join(content)+"</table></html>")


def unfinished(db,run,resumed_at=""):
    """Prioritize the initial sweep only. Revisit redirected links once per cycle."""
    chains=coverage(db)
    for row in db.execute("""SELECT c.*,w.state FROM crawl c JOIN walk w USING(target,rf)
             WHERE c.next>1 AND NOT EXISTS(SELECT 1 FROM recoveries r
             WHERE r.run=? AND r.target=c.target AND r.rf=c.rf AND r.n=c.next
             AND NOT (r.result IN ('error','unconfirmed') AND r.at<?))
             ORDER BY w.state='gap' DESC,c.touched,c.rowid""",(run,resumed_at)):
        chain=chains.get((row["target"],row["rf"]),{})
        if row["state"]=="gap" or not chain.get("completed"):
            return row


def allow_tail(db):
    """Keep fresh searches running, pace discovery against successful inspections across runs."""
    # A large page can add 50+ IDs. Count completed work since recent additions,
    # not elapsed time or apparent removals due to a scope migration.
    saved=0
    added=0
    for kind,result,total in db.execute(
            "SELECT kind,result,total FROM flow_events ORDER BY rowid DESC LIMIT 81"):
        if kind=="detail" and result=="saved":
            saved+=1
        if added:
            growth=added-total
            if growth<0:
                break
            if growth and saved<min(60,growth+(growth+3)//4):
                return False
        added=total
    return True


def overdue_head(db,run):
    """Across restarts, rescue old region heads before beginning the following sweep."""
    return db.execute("""SELECT c.* FROM crawl c JOIN walk w USING(target,rf)
        WHERE c.head>0 AND c.head<? AND NOT EXISTS(
            SELECT 1 FROM page_events e WHERE e.run=? AND e.target=c.target AND e.rf=c.rf AND e.requested=1)
        ORDER BY c.head,c.rowid LIMIT 1""",(time.time()-5400,run)).fetchone()


def choose_page(db,run,gpu=(),rolling=False):
    cutoff=int(time.time())-3600 if rolling else 0
    # Every enabled keyword before another front page of the same keyword.
    front=db.execute("""SELECT c.* FROM crawl c JOIN walk w USING(target,rf)
        WHERE NOT EXISTS(SELECT 1 FROM page_events e WHERE e.run=? AND e.target=c.target AND e.requested=1)
          AND NOT EXISTS(SELECT 1 FROM page_events h WHERE ? > 0 AND h.target=c.target AND h.rf=c.rf
                         AND h.requested=1 AND h.actual=1 AND h.state NOT IN ('gap','error') AND unixepoch(h.at)>?)
        ORDER BY (? > 0 AND c.head<?) DESC,c.target IN (SELECT value FROM json_each(?)) DESC,c.head,c.rowid LIMIT 1""",
        (run,cutoff,cutoff,cutoff,cutoff-1800,a.dump(list(gpu)))).fetchone()
    # Give unfinished searches priority and rotate them across categories.
    deeper=db.execute("""SELECT c.* FROM crawl c JOIN walk w USING(target,rf)
        WHERE c.next>1 AND (w.state!='gap' OR NOT EXISTS
        (SELECT 1 FROM page_events e WHERE e.run=? AND e.target=c.target AND e.rf=c.rf AND e.requested=c.next))
        ORDER BY EXISTS(SELECT 1 FROM page_events e
        WHERE e.target=c.target AND e.rf=c.rf AND e.state IN ('empty','last','single','no-next')),
        c.touched,c.rowid LIMIT 1""",(run,)).fetchone()
    extra=db.execute("""SELECT c.* FROM crawl c JOIN walk w USING(target,rf)
        WHERE NOT EXISTS(SELECT 1 FROM page_events e WHERE e.run=? AND e.target=c.target AND e.rf=c.rf AND e.requested=1)
          AND NOT EXISTS(SELECT 1 FROM page_events h WHERE ? > 0 AND h.target=c.target AND h.rf=c.rf
                         AND h.requested=1 AND h.actual=1 AND h.state NOT IN ('gap','error') AND unixepoch(h.at)>?)
        ORDER BY w.state!='new',c.head,c.rowid LIMIT 1""",(run,cutoff,cutoff)).fetchone()
    return front,deeper,extra


def next_link(url,candidate,n):
    """Use the displayed category route only on the same origin and for the next page."""
    if not candidate:
        return None
    old=urlsplit(url)
    new=urlsplit(candidate)
    args=dict(parse_qsl(old.query))
    nxt=dict(parse_qsl(new.query))
    if (new.scheme!="https" or new.netloc!=old.netloc or new.path!=old.path or
        nxt.get("p")!=str(n+1) or ("q" in nxt and nxt["q"]!=args.get("q"))):
        return None
    args["p"]=str(n+1)
    return old._replace(query=urlencode(args),fragment="").geturl()


def assess_page(browser,n,rows,signature,previous):
    missing=set(getattr(browser,"missing",[]))
    pager=getattr(browser,"pager","unknown")
    actual=getattr(browser,"current_page",None)
    if actual is None and "p" not in missing:
        actual=n
    if actual!=n or (n>1 and rows and signature==previous):
        return actual,"gap"
    if not rows or pager=="empty":
        return actual,"empty"
    if getattr(browser,"next_page",None) is False or pager=="last":
        return actual,"last"
    if pager=="no-navigation" and len(rows)<50:
        return actual,"single" if n==1 else "no-next"
    if getattr(browser,"next_page",None)==n+1:
        return actual,"next"
    return actual,"probe"


def record(db,run,kind,lane,task,result):
    db.execute("INSERT INTO flow_events VALUES(?,?,?,?,?,?,?,?)",
        (run,a.now(),kind,lane,task,pending(db),eligible_count(db),result))


def regions(db,write):
    """Count distinct IDs from retained search responses, separate from seller screening."""
    import csv
    import io
    groups={r["target"]:[set(),set(),set()] for r in db.execute("SELECT DISTINCT target FROM crawl")}
    for page in db.execute("SELECT page,target,missing,config,rows_json FROM pages"):
        k=page["target"]
        missing=set(json.loads(page["missing"]))
        rf=page["page"]<0
        if k not in groups or "p" in missing:
            continue
        if rf and str(json.loads(page["config"]).get("filters",{}).get("d"))!="1":
            continue
        for raw in json.loads(page["rows_json"]):
            lid=urlsplit(raw.get("url") or "").path.rstrip("/").rsplit("_",1)[-1]
            if not lid.isdigit():
                continue
            if accepts(raw,rf,missing):
                groups[k][int(rf)].add(lid)
            elif not rf:
                groups[k][2].add(lid)
    known={x[0] for x in db.execute("SELECT DISTINCT id FROM details")}
    chains=coverage(db)
    out=io.StringIO()
    w=csv.writer(out,delimiter=";",lineterminator="\n")
    w.writerow(["Запрос","ID из СПб","ID из других городов с доставкой в поиске РФ",
                "Иногородние в выдаче СПб пропущены","Уникальные по обеим выдачам",
                "Есть подробности хотя бы раз","Последний полный обход СПб, стр.","Последний полный обход РФ, стр."])
    for k,(sp,rf,other) in sorted(groups.items()):
        ids=sp|rf
        w.writerow([k,len(sp),len(rf),len(other),len(ids),len(ids&known),
                    *[chains.get((k,r),{}).get("completed") or "" for r in (0,1)]])
    write("regions.csv",chr(65279)+out.getvalue())


def live(write):
    write("live.html", """<!doctype html><html lang=ru><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Авито · ход сбора</title>
<style>body{margin:0;font:16px system-ui;background:#133446;color:white}
header{display:flex;gap:1em;align-items:center;padding:12px 4%;flex-wrap:wrap}
a{color:#9cfae6}iframe{border:0;width:100%;flex:1;background:#eff4f5}
body{height:100vh;display:flex;flex-direction:column}small{color:#d3e5f1}</style>
<header><strong>Авито</strong><small id=clock>Обновление каждые 20 секунд</small>
<a href="regions.csv">Регионы CSV</a><a href="market.html">Предложения</a>
<button id=pause>Пауза обновления</button></header>
<iframe id=queue title="Журнал очереди" src="flow.html"></iframe>
<script>
const view=document.getElementById("queue"), button=document.getElementById("pause")
let paused=false
button.onclick=()=>{paused=!paused;button.textContent=paused?"Возобновить":"Пауза обновления"}
setInterval(()=>{
  if(paused || document.hidden)return
  view.src="flow.html?t="+Date.now()
  document.getElementById("clock").textContent="Проверено в "+new Date().toLocaleTimeString("ru-RU")+" · каждые 20 секунд"
},20000)
</script></html>""")


def hourly_progress(db):
    """Wall-clock rates include pauses, search traffic and manual checks."""
    boundary=int(time.time())-3600
    previous=db.execute("SELECT backlog FROM flow_events WHERE unixepoch(at)<=? ORDER BY rowid DESC LIMIT 1",
                        (boundary,)).fetchone()
    last=db.execute("SELECT backlog FROM flow_events ORDER BY rowid DESC LIMIT 1").fetchone()
    saved,errors,pages=db.execute("""SELECT count(DISTINCT CASE WHEN kind='detail' AND result='saved' THEN task END),
        count(CASE WHEN kind='detail' AND result='error' THEN 1 END),
        count(CASE WHEN kind='page' THEN 1 END) FROM flow_events WHERE unixepoch(at)>?""",(boundary,)).fetchone()
    return dict(saved=saved,errors=errors,pages=pages,net=previous[0]-last[0] if previous and last else None)


def status(db,run,write,cfg=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='qualified'").fetchone():
        return
    row=db.execute("SELECT coverage FROM scans WHERE run=?",(run,)).fetchone()
    log=json.loads(row[0] or "{}")
    start=log.get("_flow")
    pairs=log.get("_pairs",{}).get("events",[])
    paired_seconds=sum(x["ms"] for x in pairs)/1000
    blocked=sum(x["blocked"] for x in pairs)
    if not start:
        return
    counts=Counter()
    for lane,n in db.execute("SELECT lane,count(*) FROM flow_events WHERE run=? AND at>=? AND result='saved' GROUP BY lane",(run,start['start'])):
        counts[lane]=n
    waiting=dict(db.execute("SELECT category,count(*) FROM inbox JOIN lanes USING(id) JOIN qualified USING(id) WHERE checked=0 OR failed<>0 GROUP BY category"))
    total=eligible_count(db)
    left=pending(db)
    delta=left-start["pending"]
    hrs=max(.001,(datetime.fromisoformat(a.now())-datetime.fromisoformat(start["start"])).total_seconds()/3600)
    speed=-delta/hrs
    eta=f"{left/speed:.1f} ч" if speed>0 else "пока очередь не сокращается"
    walks=[dict(r) for r in db.execute("""SELECT w.*,c.next FROM walk w JOIN crawl c USING(target,rf)
                                        ORDER BY w.target,w.rf""")]
    events=[dict(r) for r in db.execute("SELECT * FROM page_events WHERE run=? ORDER BY rowid",(run,))]
    chains=coverage(db)
    finished=0
    for w in walks:
        w["chain"]=chains.get((w["target"],w["rf"]),{})
        finished+=bool(w["chain"].get("completed"))
    heads={(x["target"],x["rf"]) for x in events if x["requested"]==1 and x["state"] not in ("gap","error")}
    reached=len({k for k,_ in heads})
    both=len(heads)-reached
    inferred=sum(w["chain"].get("terminal") in ("single","no-next") for w in walks)
    audit=None
    if cfg and cfg.get("audit_revision"):
        import avito_sweep
        from avito_coverage_audit import summarize
        revision=cfg["audit_revision"]
        audit=summarize(db,avito_sweep.inspect(db,cfg["groups"],revision),revision,chains)
        finished=audit["revision_finished"]
        inferred=audit["status"].get("inferred",0)
    data=dict(run=run,at=a.now(),baseline=start,both=both,pairs=pairs,inferred=inferred,added=total-start["total"],pending=left,change=delta,
              saved=dict(counts),deferred=unscoped(db),waiting=waiting,finished=finished,covered=reached,walks=walks,pages=events)
    pacing=log.get("_pacing",{})
    data["pacing"]=pacing
    if audit:
        data["coverage_audit"]=audit
        coverage_text=(f'<a href="sweep.html">Обход с проверкой фильтров</a> · '
                       f'{finished} из {audit["routes"]} направлений. Явный конец у {finished-inferred}, '
                       f'косвенный у {inferred}. Хотя бы раз за всю историю завершено {audit["historical_finished"]}. '
                       f'Самая ранняя учтённая страница · {escape(audit["oldest_page"] or "—")}.')
    else:
        coverage_text=f"По журналу переходов завершено {finished} из {len(walks)} направлений. Косвенный конец у {inferred}."
    if log.get("_background_reports"):
        data["queue_modes"]=log.get("_queue_modes",{})
        data["streamed"]=log.get("_streamed",0)
        data["last_hour"]=hourly_progress(db)
    history="".join(f"<li>{escape(e['at'])} · {e['width']} × {e['interval']} с · {escape(e['reason'])}</li>"
                    for e in reversed(pacing.get("changes",[])))
    write("flow.json",a.dump(data))
    audit_report(db,write)
    if not (a.HOME/"live.html").exists():
        live(write)
    out=[f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>Очередь Авито</title><style>body{{font:16px/1.5 system-ui;background:#eff4f5;color:#133446;margin:4%}}
    table{{border-collapse:collapse;background:white;width:100%}}td,th{{padding:9px;border-bottom:1px solid #dce6e8;text-align:left}}
    a{{color:#006869}}section{{overflow:auto}}small{{color:#456}}b{{color:#993c14}}</style>
    <a href="market.html">Предложения</a> · <a href="coverage.html">Разбор запросов</a> · <a href="regions.csv">Регионы CSV</a> · <a href="page-audit.html">Проверка переходов</a>
    <h1>Очередь · цикл {run}</h1><small>Обновлено {data['at']} · время UTC</small>
    <p>В начале {start['pending']} · добавилось ID {data['added']} · успешно открыто {sum(counts.values())}
    · осталось <b>{left} ({delta:+d})</b>. Прогноз при сохранении темпа — {eta}.</p>
    <p>Вне очереди до появления в нужной выдаче · {unscoped(db)} ID. Они не считаются прочитанными.</p>\n    <p>Ответы в этом цикле по {reached} из {len(walks)//2} запросов. Оба региона проверены по {both} запросам.</p>
    <details><summary>Режим карточек · {pacing.get('width','—')} × {pacing.get('interval','—')} с</summary><ul>{history}</ul></details>
    <p>Парных загрузок поиска · {len(pairs)} за {paired_seconds:.1f} с. Вкладок с ограничением · {blocked}.</p>
    <p>{coverage_text} Ошибки и пропуски не считаются концом выдачи.</p>
    <table><tr><th>Категория<th>Прочитано<th>В очереди"""]
    for k,v in LABELS.items():
        out.append(f"<tr><td>{v}<td>{counts[k]}<td>{waiting.get(k,0)}")
    out.append("</table><h2>Последний обход по направлениям</h2><section><table><tr><th>Поиск<th>Регион<th>Последняя страница<th>Следующая<th>Статус<th>Дата UTC<th>Последний полный обход, стр.<th>Завершён UTC")
    states={"revisit":"повтор с первой страницы","new":"в очереди","next":"есть продолжение","probe":"проверяем продолжение","gap":"переход не подтверждён",
            "empty":"пусто","last":"последняя","single":"одна, нет навигации","no-next":"нет навигации","error":"ошибка"}
    for x in walks:
        out.append(f"""<tr><td>{escape(x['target'])}<td>{'РФ' if x['rf'] else 'СПб'}<td>{x['depth'] or '—'}
          <td>{x['next'] or '—'}<td>{escape(states.get(x['state'],x['state']))}<td>{escape(x['updated'] or '—')}
          <td>{x['chain'].get('completed') or '—'}<td>{escape(x['chain'].get('ended') or '—')}""")
    write("flow.html","".join(out)+"</table></section></html>")
