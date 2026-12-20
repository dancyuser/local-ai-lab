"""Durable page and listing queues. No page count or detail count ceiling."""
import hashlib
import json
import re
import time
from html import escape
from urllib.parse import urlsplit

import avito_hourly as a

ROOT = "/tovary_dlya_kompyutera/komplektuyuschie"
GENERAL = ROOT+"-ASgBAgICAUTGB~pm"
CATEGORIES = {
    "gpu": (ROOT+"/videokarty-ASgBAgICAkTGB~pm7gmmZw","ASgBAgICA0TGB~pm7gmmZ6T~F7K5mwM"),
    "cpu": (ROOT+"/protsessory-ASgBAgICAkTGB~pm7gniZw","ASgBAgICA0TGB~pm7gniZ6T~F7K5mwM"),
    "board": (ROOT+"/materinskie_platy-ASgBAgICAkTGB~pm7gnOZw","ASgBAgICA0TGB~pm7gnOZ_KKDqSClAE"),
    "ram": (ROOT+"/operativnaya_pamyat-ASgBAgICAkTGB~pm7gnYZw","ASgBAgICA0TGB~pm7gnYZ6T~F7K5mwM"),
    "ssd": ("/tovary_dlya_kompyutera/komplektuyushie/zhyostkie_diski/ssd-ASgBAgICA0TGB~pm7gmwZ9LpE7LK6xE",
            "ASgBAgICBETGB~pm7gmwZ9LpE7LK6xGk_heyuZsD"),
    "bundle": (GENERAL,"ASgBAgICAkTGB~pmpP4XsrmbAw"),
}


# Use the existing components route and rating token until dedicated paths are verified.
for category in ("psu", "cooling", "case"):
    CATEGORIES[category] = CATEGORIES["bundle"]


def grade(count):
    if count is None:
        return "нет данных"
    if count==0:
        return "без отзывов"
    return ("сомнительно" if count<5 else "приемлемо" if count<10 else
            "содержательно" if count<100 else "проверенный")


def screen(x):
    x["review_grade"] = grade(x.get("reviews"))
    x["city"] = urlsplit(x["url"]).path.split("/")[1]
    reason = None
    if x.get("rating") is None:
        reason = "рейтинг неизвестен"
    elif x["rating"]<4.7:
        reason = "рейтинг ниже 4,7"
    elif x["city"]!="sankt-peterburg" and x.get("delivery") is not True:
        reason = "нет Авито Доставки" if x.get("delivery") is False else "доставка не подтверждена"
    x["seller_issue"] = reason
    return reason


def query(g, nationwide):
    path,token = CATEGORIES.get(g.get("category"),(GENERAL,None))
    filters = dict(g.get("filters",{}),localPriority=0,cd=1,f=token)
    if nationwide:
        filters["d"]=1
    return dict(g,url="https://www.avito.ru/"+("rossiya" if nationwide else "sankt-peterburg")+path,
                filters=filters,city_slug=None)


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS filter_checks(run INTEGER,at TEXT,target TEXT,rf INTEGER,page INTEGER,
        verified INTEGER,report TEXT);
    CREATE TABLE IF NOT EXISTS read_failures(run INTEGER,at TEXT,id TEXT,reason TEXT,PRIMARY KEY(run,id));
    CREATE TABLE IF NOT EXISTS pages(run INTEGER,target TEXT,page INTEGER,at TEXT,config TEXT,
        missing TEXT,rows_json TEXT,PRIMARY KEY(run,target,page));
    CREATE TABLE IF NOT EXISTS crawl(target TEXT,rf INTEGER,next INTEGER,head REAL DEFAULT 0,
        touched REAL DEFAULT 0,signature TEXT,PRIMARY KEY(target,rf));
    CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY,raw TEXT,at TEXT,source TEXT,
        matched INTEGER,checked REAL DEFAULT 0,failed INTEGER DEFAULT 0);
    CREATE INDEX IF NOT EXISTS inbox_age ON inbox(checked,failed);

    CREATE TABLE IF NOT EXISTS inspections(run INTEGER,id TEXT,data TEXT,PRIMARY KEY(run,id));
    """)


def classify(raw, groups, detail=None):
    basic = a.card(raw,{"city_slug":None})
    if not basic or (basic["price"] or 0)>150000:
        return
    title = basic["title"]
    permitted = [g for g in groups if g.get("title_pattern") and
                 (basic["mixed"] or not any(w.lower() in title.lower() for w in g.get("exclude",[])))]
    matches = [g for g in permitted if re.search(g["title_pattern"],title,re.I)]
    if not matches and detail:
        attrs = detail.get("attributes") or ""
        matches = [g for g in permitted if re.search(g["title_pattern"],attrs,re.I)]
        if not matches:
            from avito_quality import lines
            prices = list(lines(detail.get("description") or ""))
            matches = [g for g in permitted if any(re.search(g["title_pattern"],line,re.I) for line,_,_ in prices)]
    # Specific model before broader families. Keep secondary matches for auditing.
    matches.sort(key=lambda g:(g["id"].endswith("-other"),g["category"]!="bundle"))
    g = matches[0] if matches else {}
    basic.update(target=g.get("id"),category=g.get("category"),pattern=g.get("title_pattern"),
                 aliases=[m["id"] for m in matches],bounds={"pmax":150000},stream=True)
    return basic


def remember(db,run,x,stamp):
    if not x.get("target"):
        return
    db.execute("DELETE FROM seen WHERE run=? AND id=?",(run,x["id"]))
    db.execute("INSERT INTO seen VALUES(?,?,?,?,?,?)",(run,x["target"],x["id"],stamp,x["price"],a.dump(x)))


def offer_text(value):
    # Keep model suffixes, numeric punctuation, units and signs intact.
    return " ".join(str(value or "").casefold().split()).strip()


def offer_price(value):
    text=offer_text(value)
    if re.fullmatch(r"[\d ]+\s*(?:₽|руб\.?)?",text):
        return re.sub(r"\D","",text)
    return text


def same_offer(old,raw):
    if (offer_price(old.get("price"))!=offer_price(raw.get("price"))
            or offer_text(old.get("title"))!=offer_text(raw.get("title"))):
        return False
    earlier,later=(offer_text(x.get("excerpt")) for x in (old,raw))
    if not earlier or not later or earlier==later:
        return True
    shorter,longer=sorted((earlier,later),key=len)
    prefix=re.sub(r"(?:…|\.{3})$","",shorter).rstrip()
    return len(prefix)>=60 and prefix!=shorter and longer.startswith(prefix)


def enqueue(db,run,raw,groups,source,stamp):
    item = classify(raw,groups)
    if not item:
        return
    lid = item["id"]
    prev = db.execute("SELECT * FROM inbox WHERE id=?",(lid,)).fetchone()
    old = json.loads(prev["raw"]) if prev else {}
    same = same_offer(old,raw)
    if same and old.get("excerpt") and len(raw.get("excerpt") or "")<len(old["excerpt"]):
        raw=dict(raw,excerpt=old["excerpt"])
    if prev and same and prev["at"][:10]==stamp[:10] and raw.get("delivery") is None and old.get("delivery") is not None:
        raw = dict(raw,delivery=old["delivery"],delivery_source=old.get("delivery_source"))
        item.update(delivery=raw["delivery"],delivery_source=raw.get("delivery_source"))
    db.execute("""INSERT INTO inbox(id,raw,at,source,matched,checked,failed) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET raw=excluded.raw,at=excluded.at,source=excluded.source,
        matched=excluded.matched,checked=excluded.checked,failed=excluded.failed""",
        (lid,a.dump(raw),stamp,source,int(bool(item["target"])),prev["checked"] if same and prev else 0,
         prev["failed"] if same and prev else 0))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='lanes'").fetchone():
        from avito_flow import register
        if not same:
            db.execute("DELETE FROM parse_delays WHERE id=?",(lid,))
        register(db,lid,item)
        db.execute("INSERT OR IGNORE INTO qualified VALUES(?,?,?)",
                   (lid,"spb" if urlsplit(raw["url"]).path.startswith("/sankt-peterburg/") else "rf",stamp))
    if run is not None and not db.execute("SELECT 1 FROM details WHERE id=? AND run=?",(lid,run)).fetchone():
        remember(db,run,item,stamp)
    return lid,item.get("price")


def visit(db,run,groups,job,browser,info,partial=None):
    raw = json.loads(job["raw"])
    lid = job["id"]
    if raw.get("delivery") is None and db.execute(
            "SELECT 1 FROM qualified WHERE id=? AND origin='rf'",(lid,)).fetchone():
        raw.update(delivery=True,delivery_source="d=1")
    info["attempted"]+=1
    try:
        if partial is None:
            detail = browser.read(raw["url"],True)
        else:
            from avito_native import completed_detail
            detail=completed_detail(raw["url"],partial)
    except ValueError as exc:
        info["errors"][lid]=str(exc)
        db.execute("INSERT OR REPLACE INTO read_failures VALUES(?,?,?,?)",(run,a.now(),lid,str(exc)[:160]))
        if str(exc)=="listing unavailable":
            db.execute("UPDATE inbox SET checked=?,failed=0 WHERE id=?",(time.time(),lid))
            db.execute("DELETE FROM parse_delays WHERE id=?",(lid,))
            return
        if job["failed"]:
            db.execute("INSERT OR REPLACE INTO parse_delays VALUES(?,?)",(lid,time.time()+86400))
        db.execute("UPDATE inbox SET failed=?,checked=strftime('%s','now')-82800 WHERE id=?",(run,lid))
        return
    if detail.get("reviews") is None:
        detail["review_source"]="выдача" if a.metrics(dict(raw)).get("reviews") is not None else "нет данных"
    else:
        detail["review_source"]="карточка"
    if detail.get("currentPrice"):
        raw["price"]=detail["currentPrice"]
    if detail.get("currentTitle"):
        raw["title"]=detail["currentTitle"]
    stamp = a.now()
    from avito_dates import publication
    detail.update(publication(detail.get("published"),stamp))
    db.execute("INSERT OR REPLACE INTO details VALUES(?,?,?,?)",(run,lid,stamp,a.dump(detail)))
    db.execute("UPDATE inbox SET checked=?,failed=0 WHERE id=?",(time.time(),lid))
    db.execute("DELETE FROM parse_delays WHERE id=?",(lid,))
    info["saved"]+=1
    item = classify(raw,groups,detail)
    db.execute("DELETE FROM seen WHERE run=? AND id=?",(run,lid))
    if item:
        item.update({k:v for k,v in detail.items() if v is not None and k in ("delivery","reviews","rating","author","published","published_at","published_date","published_precision")})
        if detail.get("delivery") is not None:
            item["delivery_source"]=detail.get("delivery_source") or "карточка"
        screen(item)
        if not detail.get("currentPrice") and job["at"][:10]!=stamp[:10]:
            item["price"]=None
        remember(db,run,item,stamp)
        db.execute("INSERT OR REPLACE INTO inspections VALUES(?,?,?)",(run,lid,a.dump(item)))


def address(db,cfg,groups,job,deep):
    key,rf=job["target"],job["rf"]
    g=query(next(g for g in groups if g["id"]==key),rf)
    n=job["next"] if deep else 1
    return g,n,a.search(cfg,g,n)


def audit_head(db,run,revision,peer=None):
    """Use the latest head. Retry a failed response once after five minutes."""
    return db.execute("""WITH history AS (
        SELECT target,rf,max(rowid) AS last_id,sum(run=?) AS tries
        FROM filter_checks WHERE page=1 AND rowid>=(
            SELECT min(rowid) FROM filter_checks WHERE json_extract(report,'$.version')=?
        ) AND coalesce(json_extract(report,'$.version'),?)=?
        GROUP BY target,rf
    )
    SELECT c.* FROM crawl c LEFT JOIN history h USING(target,rf)
        LEFT JOIN filter_checks f ON f.rowid=h.last_id
    WHERE (? IS NULL OR (c.target=? AND c.rf=?))
        AND coalesce(json_extract(f.report,'$.accepted'),0)=0
        AND (h.last_id IS NULL OR (h.tries<2 AND
             strftime('%s',f.at)+300<=CAST(strftime('%s','now') AS INTEGER)))
    ORDER BY h.last_id IS NULL DESC,c.target IN ('x99-kit','sp3-kit') DESC,c.head,c.rowid LIMIT 1""",
        (run,revision,revision,revision,peer and peer[0],peer and peer[0],peer and peer[1])).fetchone()


def paired_jobs(db,run,cfg,groups,task,deep,browser,log,auditing=False,sweep_items=None,due_jobs=None):
    if cfg.get("adaptive_details") and log.get("_pacing",{}).get("level")==3:
        return [task]
    if not getattr(browser,"pairing",False) or browser.pending:
        return [task]
    peer=db.execute("""SELECT c.* FROM crawl c WHERE target=? AND rf=?
        AND (?=0 OR c.next>1) AND NOT EXISTS(SELECT 1 FROM page_events e
            WHERE e.run=? AND e.target=c.target AND e.rf=c.rf AND e.requested=
            CASE WHEN ? THEN c.next ELSE 1 END)""",
        (task["target"],1-task["rf"],deep,run,deep)).fetchone()
    if deep and sweep_items is not None:
        import avito_sweep
        peer=avito_sweep.peer(db,sweep_items,task)
    if due_jobs is not None and not auditing:
        peer=next((r for r in due_jobs if (r["target"],r["rf"])!=(task["target"],task["rf"])
                   and (not deep or r["state"]!="gap")),None)
    if auditing:
        peer=audit_head(db,run,cfg["audit_revision"],(task["target"],1-task["rf"]))
    if not peer:
        return [task]
    if not auditing and not deep and cfg.get("stable_pacing") and db.execute("""SELECT 1 FROM page_events
            WHERE target=? AND rf=? AND requested=1 AND actual=1 AND state NOT IN ('gap','error')
            AND unixepoch(at)>? LIMIT 1""",(peer["target"],peer["rf"],int(time.time())-3600)).fetchone():
        return [task]
    jobs=sorted([task,peer],key=lambda x:x["rf"])
    urls=[address(db,cfg,groups,t,deep)[2] for t in jobs]
    timing=browser.pair(*urls)
    if timing is None:
        return jobs
    measured=timing
    if timing["ms"]<25000 and not timing["blocked"] and timing.get("left") and timing.get("right"):
        # URL repair includes explicit 2.5 s and 3.5 s waits. Preserve the
        # measured wall time, excluding only these waits in latency feedback.
        costs=[]
        for uri,side in zip(urls,("left","right")):
            attempts=(browser.cached.get(uri,{}).get("filters") or {}).get("attempts",[])
            costs.append(max(0,timing[side]-(6000 if any(x.get("method")=="url" for x in attempts) else 0)))
        measured=dict(timing,ms=max(costs))
    adapt_details(cfg,log,measured,bool(browser.pending))
    log.setdefault("_pairs",{"events":[]})["events"].append(dict(target=task["target"],at=a.now(),**timing))
    if timing["blocked"]==2:
        del browser.cached[urls[1]]
        return jobs[:1]
    # Commit the successful region before waiting on any restricted sibling.
    if browser.cached[urls[0]].get("blocked"):
        jobs.reverse()
    return jobs


def read_search(db,run,key,rf,n,browser,url):
    browser.filters={}
    verified=False
    try:
        rows=browser.read(url)
        proof=browser.filters.get("evidence",{})
        # A URL token alone did not enforce the rating in real motherboard searches.
        if proof.get("f")=="url":
            proof["f"]="local"
        if proof.get("f")=="local":
            browser.filters["excluded_rating"]=sum((a.metrics(dict(r)).get("rating") or 0)<4.7 for r in rows)
        if proof:
            browser.filters["accepted"]=False
            browser.filters["rows"]=len(rows)
        verified=(bool(browser.filters.get("evidence")) and not browser.filters.get("missing")
                  and "local" not in browser.filters["evidence"].values())
        return rows
    except ValueError as exc:
        if getattr(browser,"require_filters",False):
            browser.filters.update(accepted=False,reason=str(exc)[:160])
        raise
    finally:
        if browser.filters or getattr(browser,"require_filters",False):
            if getattr(browser,"audit_revision",None) and not browser.filters.get("version"):
                browser.filters.update(version=browser.audit_revision,accepted=False,missing=["response"])
            db.execute("INSERT INTO filter_checks VALUES(?,?,?,?,?,?,?)",
                       (run,a.now(),key,rf,n,int(verified),a.dump(browser.filters)))


def page(db,run,cfg,groups,job,deep,browser,log,model_path=None):
    import avito_flow as flow
    key,rf=job["target"],job["rf"]
    g,n,url=address(db,cfg,groups,job,deep)
    if model_path:
        url=model_page_url(url,model_path)
    stat=log.setdefault(key,{})
    for counter in ("pages","cards","broken","rejected"):
        stat.setdefault(counter,0)
    stat["url"]=url
    column="touched" if deep else "head"
    try:
        rows=read_search(db,run,key,rf,n,browser,url)
    except ValueError as exc:
        stat["error"]=str(exc)
        db.execute(f"UPDATE crawl SET {column}=? WHERE target=? AND rf=?",(time.time(),key,rf))
        if deep or not job["next"]:
            db.execute("UPDATE walk SET state='gap',updated=? WHERE target=? AND rf=?",(a.now(),key,rf))
        db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,NULL,'unknown','error',NULL,0,0,'[]',NULL)",
                   (run,a.now(),key,rf,n))
        return "error"
    missing=set(getattr(browser,"missing",[]))
    if browser.filters.get("evidence",{}).get("f")=="local":
        missing.add("f")
    if missing:
        stat["unverified"]=sorted(set(stat.get("unverified",[]))|missing)
    if stat.get("error","").startswith("filters unconfirmed"):
        stat.pop("error")
    stamp=a.now()
    rows=[dict(r,url=(r.get("url") or "").split("?")[0].split("#")[0]) for r in rows]
    signature=hashlib.sha256(a.dump(sorted({r["url"].rsplit("_",1)[-1] for r in rows})).encode()).hexdigest()
    actual,state=flow.assess_page(browser,n,rows,signature,job["signature"])
    if browser.filters:
        browser.filters.update(event_at=stamp,actual=actual,state=state,accepted=state!="gap" and actual==n)
        db.execute("""UPDATE filter_checks SET report=?,verified=verified AND ? WHERE rowid=(
                SELECT max(rowid) FROM filter_checks WHERE run=? AND target=? AND rf=? AND page=?)""",
                (a.dump(browser.filters),int(browser.filters["accepted"]),run,key,rf,n))
    if rf and "d" not in missing and state!="gap":
        for raw in rows:
            if raw.get("delivery") is None:
                raw.update(delivery=True,delivery_source="d=1")
    if deep:
        log.setdefault("_routes",{}).setdefault(key,{})[f"{rf}/{n}"]=dict(
            via=getattr(browser,"via","unknown"),actual=actual,pager=getattr(browser,"pager","unknown"),
            path=getattr(browser,"final_path","")[:200])
    before=flow.eligible_count(db)
    if state=="gap":
        stat["error"]="unconfirmed or repeated page"
    else:
        db.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,?,?)",
                   (run,key,-n if rf else n,stamp,a.dump(g),a.dump(sorted(missing)),a.dump(rows)))
        if browser.filters.get("accepted") and browser.filters.get("evidence",{}).get("f") in ("local","control"):
            from avito_observations import archive_page, SCHEMA
            db.execute(SCHEMA)
            archive_page(db,run,key,-n if rf else n,stamp,rows,missing)
        stat["pages"]+=1
        stat["cards"]+=len(rows)
        stat["rf" if rf else "spb"]=n
        offers=[]
        counts=dict(low=0,scope=0,price=0,unknown_rating=0,unknown_price=0,malformed=0,passed=0)
        for raw in rows:
            rating=a.metrics(dict(raw)).get("rating")
            if rating is None:
                counts["unknown_rating"]+=1
            if browser.filters.get("evidence",{}).get("f")=="local":
                if (rating or 0)<4.7:
                    counts["low"]+=1
                    stat["outside_rating"]=stat.get("outside_rating",0)+1
                    continue
                raw["rating_source"]="local"
            elif browser.filters and rating is not None and rating<4.7:
                counts["low"]+=1
                stat["outside_rating"]=stat.get("outside_rating",0)+1
                continue
            if not flow.accepts(raw,rf,missing):
                counts["scope"]+=1
                stat["outside_scope"]=stat.get("outside_scope",0)+1
                continue
            try:
                if browser.filters:
                    item=a.card(raw,{"city_slug":None})
                    if not item:
                        counts["malformed"]+=1
                        continue
                    if (item["price"] or 0)>150000:
                        counts["price"]+=1
                        continue
                    if not item["price"]:
                        counts["unknown_price"]+=1
                observed=enqueue(db,run,raw,groups,key,stamp)
                if observed:
                    offers.append(observed)
                counts["passed"]+=1
            except ValueError:
                counts["malformed"]+=1
                stat["broken"]+=1
        if getattr(browser,"rotation",False) and browser.filters.get("accepted"):
            import avito_rotation
            avito_rotation.observe(db,key,rf,n,stamp,state in ("next","probe"),offers)
        if browser.filters:
            browser.filters["counts"]=counts
            db.execute("UPDATE filter_checks SET report=? WHERE rowid=(SELECT max(rowid) FROM filter_checks "
                       "WHERE run=? AND target=? AND rf=? AND page=?)",
                       (a.dump(browser.filters),run,key,rf,n))
    added=flow.eligible_count(db)-before
    db.execute("INSERT INTO page_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (run,stamp,key,rf,n,actual,getattr(browser,"pager","unknown"),state,signature,
                len(rows),added,a.dump(sorted(missing)),getattr(browser,"last_page",None)))
    if deep or not job["next"] or (n==1 and getattr(browser,"rotation",False) and
            db.execute("SELECT 1 FROM rotation WHERE target=? AND rf=? AND started=?",(key,rf,stamp)).fetchone()):
        href=flow.next_link(url,getattr(browser,"next_href",None),n)
        if state=="gap":
            db.execute("UPDATE walk SET state='gap',href=NULL,updated=? WHERE target=? AND rf=?",(stamp,key,rf))
        else:
            more=state in ("next","probe")
            db.execute("UPDATE walk SET depth=?,href=?,state=?,updated=? WHERE target=? AND rf=?",
                       (n,href if more else None,state,stamp,key,rf))
            db.execute("UPDATE crawl SET next=?,signature=? WHERE target=? AND rf=?",
                       (n+1 if more else 0,signature,key,rf))
    db.execute(f"UPDATE crawl SET {column}=? WHERE target=? AND rf=?",(time.time(),key,rf))
    return state


def model_page_url(url,previous_path):
    """Use only a model landing path observed under this exact category."""
    base=urlsplit(url)
    if not previous_path or not previous_path.startswith(base.path+"/"):
        return url
    suffix=previous_path[len(base.path)+1:]
    if not re.fullmatch(r"(?:category|q)-[a-zA-Z0-9_-]{1,100}",suffix):
        return url
    return base._replace(path=previous_path).geturl()


def recover(db,run,cfg,groups,job,browser,log):
    """Refresh the preceding page before following the displayed link again."""
    import avito_flow as flow
    key,rf,n=job["target"],job["rf"],job["next"]
    previous=dict(job,next=n-1,signature=None)
    actual=None
    pager="unknown"
    result="unconfirmed"
    try:
        browser.keep_next=True
        try:
            # Record the refreshed predecessor as a real filtered page, with
            # counts and signature, before attempting the next navigation.
            state=page(db,run,cfg,groups,previous,True,browser,log)
        finally:
            browser.keep_next=False
        pager=getattr(browser,"pager","unknown")
        if state in ("next","probe","single","last","no-next","empty"):
            actual=n-1
            if state in ("next","probe"):
                fresh=db.execute("SELECT * FROM crawl WHERE target=? AND rf=?",(key,rf)).fetchone()
                # If the original query repeatedly lost p on a canonical
                # model landing page, retain the observed path on the retry.
                prior=db.execute("""SELECT 1 FROM filter_checks WHERE run<? AND target=?
                        AND rf=? AND page=? AND EXISTS (SELECT 1 FROM json_each(report,'$.missing')
                        WHERE value='p') LIMIT 1""",(run,key,rf,n)).fetchone()
                landing=getattr(browser,"final_path",None) if prior else None
                result=page(db,run,cfg,groups,fresh,True,browser,log,model_path=landing)
            else:
                result="verified-last" if state=="last" else state
                db.execute("UPDATE walk SET depth=?,state=?,href=NULL,updated=? WHERE target=? AND rf=?",
                           (n-1,state,a.now(),key,rf))
                db.execute("UPDATE crawl SET next=0 WHERE target=? AND rf=?",(key,rf))
        elif state=="error":
            result="error"
    except ValueError as exc:
        log.setdefault(key,{})["error"]=str(exc)
    db.execute("INSERT OR REPLACE INTO recoveries VALUES(?,?,?,?,?,?,?,?,?)",
        (run,key,rf,n,a.now(),actual,pager,getattr(browser,"via","unknown"),result))
    if result=="gap" and flow.resume_duplicate(db,run,key,rf):
        result="duplicate"
    flow.record(db,run,"recheck",str(rf),key,result)


def detail_limits(cfg):
    width=cfg.get("detail_parallelism",1)
    delay=cfg.get("detail_interval",cfg.get("delay",10))
    if type(width) is not int or width not in (1,2,3,4):
        return 1,10
    if type(delay) not in (int,float) or not 6<=delay<=3600:
        return 1,10
    return width,delay


def adapt_details(cfg,log,timing=None,manual=False):
    """Slow down immediately. Recover one step only after a healthy time window."""
    width,interval=detail_limits(cfg)
    if not cfg.get("adaptive_details"):
        return width,interval
    state=log.setdefault("_pacing",dict(level=0,slow=0,quick=0,changes=[]))
    if cfg.get("stable_pacing"):
        state["level"]=max(2,state["level"])
    if "slow_only" not in state and state["level"]==3 and state.get("changes"):
        change=state["changes"][-1]
        state["slow_only"]=(change.get("reason")=="Долгая загрузка" and
            not any(e["at"]>=change["at"] for e in log.get("_interruptions",{}).get("events",[])))
    previous=state["level"]
    now=time.time()
    state.setdefault("since",now)
    if manual or (timing and timing["blocked"]):
        state.update(level=3,slow=0,quick=0,since=now,slow_only=False)
        reason="Ручная проверка" if manual else "Ограничение доступа"
    elif timing and previous==3:
        if timing.get("saved"):
            state["quick"]+=1
        elif not cfg.get("stable_pacing"):
            state["quick"]=0
        # A slow page can recover sooner than an actual access restriction.
        recovery=300 if state.get("slow_only") and cfg.get("rolling_details") else 900
        if state["quick"]>=10 and now-state["since"]>=recovery:
            state.update(level=2,slow=0,quick=0)
            reason=f"{recovery//60} минут после замедления и 10 успешных карточек без новых ограничений"
    elif timing:
        elapsed=timing["ms"]
        state["slow"]=state["slow"]+1 if elapsed>=12000 else 0
        state["quick"]=state["quick"]+1 if elapsed<=7000 else 0
        if elapsed>=25000 or state["slow"]>=2:
            state.update(level=min(3 if cfg.get("stable_pacing") else 2,previous+1),slow=0,quick=0)
            state["slow_only"]=True
            reason="Долгая загрузка"
        elif state["quick"]>=10 and now-state["since"]>=300:
            state.update(level=max(2 if cfg.get("stable_pacing") else 0,previous-1),slow=0,quick=0)
            reason="5 минут и 10 быстрых загрузок подряд"
    level=state["level"]
    width=min(width,4-level)
    interval=max(interval,(8,10,15,20)[level])
    if level!=previous:
        state["since"]=now
        state["changes"].append(dict(at=a.now(),reason=reason,width=width,interval=interval))
        state["changes"]=state["changes"][-100:]
    state.update(width=width,interval=interval)
    return width,interval


def plan_size(browser,cfg,width):
    if (width==2 and cfg.get("rolling_details") and cfg.get("stable_pacing") and
            getattr(browser,"rolling_supported",False) and getattr(browser,"fast_details",False)):
        # Keep at most two active tabs. Amortize the search turn over four
        # pairs when the interval is long, preserving all pacing and stops.
        return 8 if cfg.get("detail_interval",0)>=18 and not getattr(browser,"heads_due",False) else 6
    return width


def detail_jobs(db,run,listing,browser,log,cfg,planned=None,on_result=None):
    width,interval=adapt_details(cfg,log)
    if cfg.get("adaptive_details") and width==1:
        browser.delay=max(browser.delay,interval)
    if not getattr(browser,"fast_details",False) or browser.pending:
        return [listing]
    from avito_flow import pick,queue_mode
    jobs=planned[:plan_size(browser,cfg,width)] if planned else [listing]
    while not planned and len(jobs)<width:
        mode=queue_mode(log.get("_queue_position",0)+len(jobs)) if cfg.get("fresh_price_first") else "backlog"
        job=pick(db,run,jobs,mode=mode)
        if job is None:
            break
        jobs.append(job)
    if len(jobs)==1:
        return jobs
    urls=[json.loads(x["raw"])["url"] for x in jobs]
    def receive_part(index,reply):
        if type(index) is not int or not 0<=index<len(jobs):
            raise ValueError("Invalid detail index")
        if reply.get("data") and not reply.get("blocked") and not reply.get("error"):
            on_result(jobs[index],reply)
    browser.on_part=receive_part if on_result else None
    try:
        timing=browser.pair(urls[0],urls[1],detail=True,extra=urls[2:],interval=interval)
    finally:
        browser.on_part=None
    if timing is None:
        return [listing]
    adapt_details(cfg,log,timing,bool(browser.pending))
    jobs=jobs[:len(browser.cached)]
    if timing.get("starts"):
        log.setdefault("_rolling",[]).append(dict(at=a.now(),starts=timing["starts"],
                elapsed=timing["wall_ms"],blocked=timing["blocked"],count=len(jobs)))
        log["_rolling"]=log["_rolling"][-100:]
    speed=log.setdefault("_speed",dict(start=a.now(),pairs=0,load_ms=0,blocked=0))
    speed.update(pairs=speed["pairs"]+int(len(jobs)==2),load_ms=speed["load_ms"]+timing["ms"],
                 blocked=speed["blocked"]+timing["blocked"])
    db.execute("INSERT INTO detail_batches VALUES(?,?,?,?,?,?,?,?)",
               (run,browser.started_at,min(width,len(jobs)),interval,timing.get("wall_ms",timing["ms"]),timing["blocked"],
                int(bool(browser.pending)),a.dump([j["id"] for j in jobs])))
    # Simultaneous restrictions share one backoff. Leave siblings untouched in
    # the persistent queue instead of replaying stale denials after recovery.
    ready=[]
    retry=[]
    for job in jobs:
        url=json.loads(job["raw"])["url"]
        if not browser.cached[url].get("blocked"):
            ready.append(job)
        elif not retry:
            retry.append(job)
        else:
            del browser.cached[url]
    return ready+retry


def resume_pacing(db,run,cfg,log):
    if not cfg.get("stable_pacing") or "_pacing" in log:
        return
    last=db.execute("SELECT coverage FROM scans WHERE run<? ORDER BY run DESC LIMIT 1",(run,)).fetchone()
    state=json.loads(last[0] or "{}").get("_pacing") if last else None
    if state and state.get("level")==3:
        # Reopening Chrome doesn't cancel an existing recovery window.
        log["_pacing"]=dict(state,changes=[],slow=0)
    adapt_details(cfg,log)


def register_control(db,run,owner):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS stream_control(
            run INTEGER PRIMARY KEY,owner TEXT NOT NULL,finish_at TEXT)""")
        db.execute("INSERT OR REPLACE INTO stream_control VALUES(?,?,NULL)",(run,owner))


def finish_requested(db,run,browser,log):
    owner=getattr(browser,"control_owner",None)
    if not owner or browser.pending or browser.cached:
        return False
    signal=db.execute("""SELECT c.finish_at FROM stream_control c JOIN scan_owner o USING(run)
        WHERE c.run=? AND c.owner=? AND c.owner=o.token AND c.finish_at IS NOT NULL""",(run,owner)).fetchone()
    if not signal:
        return False
    log["_early_finish"]=dict(requested=signal[0],accepted=a.now())
    return True


def collect(db,run,cfg,browser,log,seconds=3300):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        return _collect(db,run,cfg,browser,log,seconds,pool)


def _collect(db,run,cfg,browser,log,seconds,pool):
    import avito_flow as flow
    from avito_audit import save
    setup(db)
    from avito_observations import backfill
    recovered = backfill(db)
    if recovered:
        log["_recovered_observations"] = recovered
    groups=[g for g in cfg["groups"] if g.get("enabled",True)]
    with db:
        db.execute("INSERT OR REPLACE INTO plans VALUES(?,?)",(run,a.dump(dict(cfg,groups=groups))))
        db.execute("DELETE FROM pages WHERE run<?",(run-24,))
        db.executemany("INSERT OR IGNORE INTO crawl(target,rf,next) VALUES(?,?,0)",
                       ((g["id"],rf) for g in groups for rf in (0,1)))
        db.execute("DELETE FROM crawl WHERE target NOT IN (SELECT json_extract(value,'$.id') FROM json_each(?))",
                   (a.dump(groups),))
    flow.prepare(db,groups,run,log)
    resume_pacing(db,run,cfg,log)
    browser.stable_pacing=bool(cfg.get("stable_pacing"))
    browser.require_filters=bool(cfg.get("require_filters"))
    db.execute("""CREATE TABLE IF NOT EXISTS detail_batches(run INTEGER,started REAL,width INTEGER,
        interval REAL,elapsed INTEGER,blocked INTEGER,manual INTEGER,ids TEXT)""")
    live_settings=bool(db.execute("PRAGMA database_list").fetchone()[2]) and hasattr(browser,"fast_details")
    resumed_at=a.now()
    if cfg.get("prepare_next") and live_settings and "_queue_position" not in log:
        previous=db.execute("SELECT coverage FROM scans WHERE run<? ORDER BY run DESC LIMIT 1",(run,)).fetchone()
        if previous:
            log["_queue_position"]=json.loads(previous[0]).get("_queue_position",0)%20
    if cfg.get("rolling_details") and live_settings and not (getattr(browser,"resuming_local",False) and "_rolling_baseline" in log):
        log["_rolling_started"]=resumed_at
        log["_rolling_baseline"]=dict(pending=flow.pending(db),total=flow.eligible_count(db),
            flow=db.execute("SELECT coalesce(max(rowid),0) FROM flow_events").fetchone()[0],
            pages=db.execute("SELECT coalesce(max(rowid),0) FROM page_events").fetchone()[0],
            interruptions=len(log.get("_interruptions",{}).get("events",[])))
        with db:
            db.execute("UPDATE scans SET coverage=? WHERE run=?",(a.dump(log),run))
    first_sweep=bool(cfg.get("finish_initial_sweep") and getattr(browser,"pairing",False))
    info=log.setdefault("_details",dict(saved=0,attempted=0,errors={}))
    deadline=time.monotonic()+seconds
    tick=0
    # Restore caution on a restart of an older scan that logged interruptions
    # before the adaptive controller was installed.
    events=log.get("_interruptions",{}).get("events",[])
    if cfg.get("adaptive_details") and events and "_pacing" not in log:
        adapt_details(cfg,log,dict(blocked=True),events[-1].get("manual",False))
    gpu=[g["id"] for g in groups if g.get("category")=="gpu"] if cfg.get("gpu_first") else []
    reports=None
    future=None
    next_report=0
    log["_background_reports"]=bool(cfg.get("background_reports") and live_settings)
    if log["_background_reports"]:
        from avito_reports import render
        reports=pool
    # One recovery per failed head when a newer filter implementation takes over.
    retry_heads=[]
    revision=cfg.get("audit_revision") if live_settings else None
    browser.audit_revision=revision
    if revision:
        import avito_sweep
        import avito_rotation
        avito_rotation.prepare(db,avito_sweep.inspect(db,groups,revision),revision)
        browser.rotation=True
        with db:
            rewound=avito_sweep.repair(db,avito_sweep.inspect(db,groups,revision))
            if rewound:
                log.setdefault("_rewound",[]).extend(rewound)

    if cfg.get("require_filters") and live_settings and not revision:
        retry_heads=list(db.execute("""SELECT c.* FROM crawl c JOIN filter_checks f USING(target,rf)
            WHERE f.page=1 AND (f.verified=0 OR json_extract(f.report,'$.evidence.f')='url')
              AND f.run=? AND f.rowid=(
              SELECT max(x.rowid) FROM filter_checks x WHERE x.target=c.target AND x.rf=c.rf AND x.page=1)
              AND coalesce(json_extract(f.report,'$.version'),0)<4 ORDER BY f.verified,f.rowid""",(run,)))
    while time.monotonic()<deadline:
        if live_settings and finish_requested(db,run,browser,log):
            break
        if cfg.get("adaptive_details") and hasattr(browser,"delay"):
            limit,interval=adapt_details(cfg,log,dict(blocked=True) if browser.pending else None,
                                     bool(browser.pending.get("manual")))
            browser.delay=max(10,cfg.get("delay",10),interval)
            if limit==1 and log["_pacing"]["level"]==3:
                browser.fast_details=False
        if hasattr(browser,"progress"):
            browser.progress=dict(run=run,pending=flow.pending(db),saved=info["saved"],
                pages=db.execute("SELECT count(*) FROM page_events WHERE run=? AND actual=requested AND state NOT IN ('gap','error')",(run,)).fetchone()[0])
        sweep=None
        if revision:
            items=avito_sweep.inspect(db,groups,revision)
            heads=avito_rotation.due(db,run)
            tails=avito_rotation.tails(db,run)
            eligible={(t["target"],t["rf"]) for t in tails}
            items=[i for i in items if (i["target"],i["rf"]) in eligible]
            sweep=avito_sweep.pending(db,items,run)
            head=heads[0] if heads else None
            browser.heads_due=bool(heads)
            extra=None
            priority=sweep or (tails[0] if tails else None)
            deep=priority
        else:
            head,deep,extra=flow.choose_page(db,run,gpu,cfg.get("stable_pacing",False))
            priority=flow.unfinished(db,run,resumed_at) if first_sweep else None
            if priority is not None:
                deep=priority
        prefer_gpu=bool(gpu and not getattr(browser,"pending",None) and
                        (getattr(browser,"fast_details",False) and detail_limits(cfg)[0]>1
                         or log.get("_detail_turn",0)%3==0))
        mode=flow.queue_mode(log.get("_queue_position",0)) if cfg.get("fresh_price_first") else "backlog"
        planned=None
        audit=audit_head(db,run,revision) if revision else None
        if (audit is not None or sweep is not None or (revision and (head or deep))) and tick%2==0:
            # This turn always opens a results page. Avoid sorting the inbox.
            listing=None
        elif cfg.get("weighted_queue"):
            from avito_queue import schedule
            planned=schedule(db,run,log.get("_queue_position",0),plan_size(browser,cfg,adapt_details(cfg,log)[0]))
            listing=planned[0] if planned else None
        else:
            listing=flow.pick(db,run,gpu_first=prefer_gpu,mode=mode)
        if not (head or deep or listing or extra or audit):
            break
        # Protect the first page of every region. Pace only additional pages.
        task=None
        overdue=flow.overdue_head(db,run) if not revision and cfg.get("rolling_details") and tick%2==0 else None
        if revision:
            if tick%2==0 or not listing:
                if audit is not None:
                    task=audit
                elif deep and (not head or tick%6==2):
                    task=deep
                else:
                    task=head
        elif retry_heads and tick%2==0 and not getattr(browser,"pending",None):
            task=retry_heads.pop(0)
        elif overdue is not None and not getattr(browser,"pending",None):
            task=overdue
        elif head and head["target"] in gpu and tick==0 and not getattr(browser,"pending",None):
            task=head
        elif priority is not None and (not listing or tick%6==0 or (cfg.get("rolling_details") and priority["state"]=="gap") or (not cfg.get("stable_pacing") and tick%6!=5)) and not (head and tick%3==1):
            task=priority
        elif (head or extra) and (not listing or tick%3==1):
            task=head or extra
        elif deep and (not listing or (cfg.get("rolling_details") and tick%3==1) or (tick%5==1 and flow.allow_tail(db))):
            task=deep
        if task is not None and task is priority and task["state"]=="gap":
            with db:
                recover(db,run,cfg,groups,task,browser,log)
        elif task is not None:
            for job in paired_jobs(db,run,cfg,groups,task,task is deep,browser,log,task is audit,
                                   items if task is sweep else None,
                                   (heads if task is head else tails if task is deep and not sweep else None)
                                   if revision else None):
                with db:
                    result=page(db,run,cfg,groups,job,task is deep,browser,log)
                    flow.record(db,run,"page",str(job["rf"]),job["target"],result)
        else:
            settings=cfg
            if live_settings:
                try:
                    settings=json.loads((a.HOME/"config.json").read_text(encoding="utf-8-sig"))
                except (OSError,ValueError):
                    settings={"detail_parallelism":1}
            done=set()
            log["_detail_turn"]=log.get("_detail_turn",0)+1
            def store_job(job,partial=None):
                if job["id"] in done:
                    return
                with db:
                    prev=info["saved"]
                    visit(db,run,groups,job,browser,info,partial)
                    if partial is None and len(jobs)==1 and log.get("_pacing",{}).get("level")==3 and not browser.pending:
                        width,_=adapt_details(settings,log,dict(blocked=False,saved=info["saved"]>prev))
                        if width>1:
                            browser.fast_details=True
                    if settings.get("fresh_price_first") or planned:
                        pos=log.get("_queue_position",0)
                        mode=job["slot"] if planned else flow.queue_mode(pos)
                        log["_queue_position"]=pos+1
                        counts=log.setdefault("_queue_modes",{})
                        counts[mode]=counts.get(mode,0)+1
                        if planned:
                            from avito_adaptive import record_outcome
                            record_outcome(log,job,info["saved"]>prev)
                    flow.mark_turn(db,job)
                    flow.record(db,run,"detail",job["category"],job["id"],
                                "saved" if info["saved"]>prev else "error")
                    if partial is not None:
                        log["_streamed"]=log.get("_streamed",0)+1
                        db.execute("UPDATE scans SET coverage=? WHERE run=?",(a.dump(log),run))
                    done.add(job["id"])
            jobs=detail_jobs(db,run,listing,browser,log,settings,planned,store_job)
            if jobs and all(job["id"] in done for job in jobs) and browser.pending.get("manual"):
                browser.pending={}
                browser.event(None)
            for job in jobs:
                if job["id"] in done:
                    browser.cached.pop(json.loads(job["raw"])["url"],None)
                else:
                    store_job(job)
        if getattr(browser,"collector_window",None) is not None:
            window=log.setdefault("_window",{})
            window.update(id=browser.collector_window,at=a.now(),count=window.get("count",0)+1)
        tick+=1
        with db:
            info["pending"]=flow.pending(db)
            info["pages_pending"]=db.execute("SELECT count(*) FROM crawl WHERE next>1").fetchone()[0]
            db.execute("UPDATE scans SET coverage=?,status='running' WHERE run=?",(a.dump(log),run))
        if db.execute("PRAGMA database_list").fetchone()[2]:
            try:
                if reports:
                    if future is None or (future.done() and time.monotonic()>=next_report):
                        if future is not None and future.exception():
                            log["_report"]={"error":str(future.exception())[:300]}
                        future=reports.submit(render,run,groups,cfg,deadline-time.monotonic()<240)
                        next_report=time.monotonic()+90
                else:
                    flow.status(db,run,a.write,cfg)
                if not reports and (tick==1 or tick%15==0):
                    if cfg.get("cycle_audit_since"):
                        import avito_cycle_audit
                        avito_cycle_audit.refresh(a.HOME,groups,cfg["cycle_audit_since"],a.write)
                    flow.regions(db,a.write)
                    items=list(a.snapshot(db,run))
                    save(db,run,a.write,items)
                    dashboard(db,run,items,a.write)
            except (ImportError,OSError,ValueError,KeyError) as exc:
                log["_report"]={"error":str(exc)[:300]}
    if reports:
        if future is not None and future.exception():
            log["_report"]={"error":str(future.exception())[:300]}
    if db.execute("PRAGMA database_list").fetchone()[2]:
        try:
            flow.regions(db,a.write)
        except OSError as exc:
            log["_regions"]={"error":str(exc)[:300]}
    if live_settings and cfg.get("cycle_audit_since"):
        try:
            import avito_cycle_audit
            avito_cycle_audit.refresh(a.HOME,groups,cfg["cycle_audit_since"],a.write)
        except (OSError,ValueError) as exc:
            log["_report"]={"error":str(exc)[:300]}
    return "partial" if (log.get("_early_finish") or info.get("pending") or info.get("pages_pending") or info["errors"] or
        any(not log.get(g["id"],{}).get("pages") for g in groups) or
        any(v.get("error") or v.get("broken") or v.get("unverified") for v in log.values() if isinstance(v,dict))) else "ok"


def delivery_ids(db,run):
    """Only when this specific search retained d=1. Never infer from location."""
    ids=set()
    for page in db.execute("SELECT config,missing,rows_json FROM pages WHERE run=? AND page<0",(run,)):
        if set(json.loads(page["missing"])) & {"d","p"}:
            continue
        if json.loads(page["config"]).get("filters",{}).get("d")!=1:
            continue
        for x in json.loads(page["rows_json"]):
            if x.get("delivery") is not False:
                ids.add(x["url"].rsplit("_",1)[-1])
    return ids


def market_level(x):
    if x.get("seller_issue") or not x.get("price") or x["price"]>150000:
        return "вне отбора"
    from avito_quality import listing_kind
    if (x.get("stream") and not x.get("aliases")) or listing_kind(x) or x["reason"] in ("проверить техническое состояние",
        "упаковка, дефект или запчасти","плата с процессором в описании",
        "модель в характеристиках расходится с названием"):
        return "отдельная проверка"
    if any(o["memory_verified"] for o in x["offers"]):
        return "проверено по тексту"
    return "цена объявления"


def dashboard(db,run,items,write):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='inbox'").fetchone():
        return
    count,waiting = db.execute("SELECT count(*),sum(checked=0 OR failed>0) FROM inbox").fetchone()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='qualified'").fetchone():
        from avito_flow import eligible_count,pending
        count,waiting=eligible_count(db),pending(db)
    pages = db.execute("SELECT count(*) FROM crawl WHERE next>1").fetchone()[0]
    unique = {x["id"]:x for x in items}
    accepted = [x for x in unique.values() if x["level"] in ("цена объявления","проверено по тексту")]
    out = [f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>Предложения и продавцы</title><style>body{{font:16px/1.5 system-ui;margin:3%;color:#123144;background:#f2f5f7}}
    td,th{{text-align:left;padding:10px;vertical-align:top;border-bottom:1px solid #dae1e3}}
    table{{width:100%;background:white;border-collapse:collapse}}a{{color:#006769}}
    input,select{{font:inherit;padding:7px;margin-bottom:12px}}section{{overflow:auto}}</style>
    <a href="flow.html">Очередь</a> · <a href="index.html">Сводка</a> · <a href="coverage.html">Поиски</a> · <a href="kits.html">Комплекты</a>
    <h1>Предложения и продавцы · цикл {run}</h1>
    <p>В очереди за всё время {count} ID, ещё не прочитано {waiting or 0}. Поисков с продолжением {pages}.</p>
    <p>Отбор по рейтингу от 4,7 и доставке · {len(accepted)} из {len(unique)} уникальных совпадений.
    Цена объявления может относиться к другой комплектации. Оценка по отзывам не гарантирует надёжность.</p>
    <select id="view"><option value="yes">Прошли отбор</option><option value="">Все</option>
    <option value="no">Требуют проверки или исключены</option></select>
    <input id="find" placeholder="Город, модель, отзывы"><b id="total"></b>
    <section><table><thead><tr><th>Группа и товар<th>Город и доставка<th>Рейтинг / отзывы<th>На обложке, ₽<th>Оценка</tr></thead><tbody>"""]
    for x in sorted(unique.values(),key=lambda i:(i["target"],i["price"] or 10**9)):
        a.canonical(x["url"])
        label = "да" if x.get("delivery") else "нет" if x.get("delivery") is False else "неизвестно"
        text = x.get("seller_issue") or x["reason"]
        out.append(f"""<tr data-pass="{'yes' if x['level'] in ('цена объявления','проверено по тексту') else 'no'}">
        <td>{escape(x['target'])}<br><a href="{escape(x['url'])}">{escape(x['title'])}</a>
        <td>{escape(x['city'])}<br>Доставка · {label} {escape(x.get('delivery_source') or '')}
        <td>{x.get('rating') or '—'} / {x.get('reviews') if x.get('reviews') is not None else '—'}
        <br>{escape(x['review_grade'])}<td>{x['price'] or '—'}<td>{escape(x['level'])}<br>{escape(text)}</tr>""")
    out.append("""</tbody></table></section><script>function filter(){
    let n=0
    for(const r of document.querySelectorAll('tr[data-pass]')){
      r.hidden=!r.dataset.pass.includes(document.querySelector('#view').value)||
      !r.textContent.toLowerCase().includes(document.querySelector('#find').value.toLowerCase().trim())
      if(!r.hidden)n++
    }
    document.querySelector('#total').textContent=' Показано '+n
    }document.addEventListener('input',filter);filter()</script></html>""")
    write("market.html","".join(out))
