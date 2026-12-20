"""Priority policy for the local inbox. Category guesses are routing hints only."""
from collections import defaultdict
from pathlib import Path
import json
import re
from statistics import median
import time

from avito_flow import freshness
from avito_adaptive import WINDOWS, catalog_hints
from avito_preliminary import suggest, preview

SLOTS = ("fresh","price","gpu","other","fresh","bundle","price","gpu","fresh","review",
         "other","fresh","price","gpu","fresh","bundle","other","price","fresh","refresh")


def price_group(category, target, title):
    """Never compare a multi-model advertisement with a single part."""
    if category not in ("gpu","cpu","board","ram","ssd") or not target or target=="other":
        return None
    if re.search(r"не\s*рабоч|неисправ|запчаст|дефект|ремонт|коробк|от \d+ до \d+|куплю|обмен|на разбор|и другие|комплект|комплет|в ассортименте",title,re.I):
        return None
    if category in ("cpu","gpu") and ("+" in title or suggest(title) in ("board","system","accessory","bundle")):
        return None
    if category=="cpu" and re.search(r"сборк|ddr|материн|плата|компьютер|платформ|сервер\b|\bпк\b",title,re.I):
        return None
    if category=="ram" and re.search(r"\d\s*[+xх*]\s*\d",title,re.I):
        return None
    if category=="cpu":
        chips=set(re.sub(r"[\s-]+","",m.lower()).replace("в","v")
                  for m in re.findall(r"\b26\d\d[\s-]*[vв][34]\b",title,re.I))
        if chips:
            return next(iter(chips)) if len(chips)==1 else None
        if target=="epyc-other":
            models=set(re.findall(r"\b7[0-9a-z]\d\d[p]?\b",title.lower()))
            return next(iter(models)) if len(models)==1 else None
    if category=="gpu":
        if len(set(re.findall(r"\b[12345]\d[056789]0\b",title)))>1:
            return None
        if target=="3060-12" and re.search(r"\b8\s*(?:gb|гб|g|г)\b",title,re.I):
            return None
    return None if target.endswith("-other") else target


def schedule(db, run, position, width, now=None):
    from avito_stream import offer_price
    now=time.time() if now is None else now
    tracked=db.execute("SELECT 1 FROM sqlite_master WHERE name='presence'").fetchone()
    missed=dict(db.execute("SELECT id,min(misses) FROM presence GROUP BY id")) if tracked else {}
    # Only a positive sighting on a route without misses can justify a repeat.
    visible=dict(db.execute("SELECT id,max(last_seen) FROM presence WHERE misses=0 GROUP BY id")) if tracked else {}
    changes={}
    if tracked and db.execute("SELECT 1 FROM sqlite_master WHERE name='offer_prices'").fetchone():
        changes=dict(db.execute("SELECT id,max(at) FROM offer_prices GROUP BY id HAVING count(*)>1"))
    unavailable=dict(db.execute("SELECT id,max(at) FROM read_failures WHERE reason='listing unavailable' GROUP BY id"))
    attempted={r[0] for r in db.execute("SELECT id FROM read_failures WHERE run=?",(run,))}
    database_path=db.execute("PRAGMA database_list").fetchone()[2]
    hints=catalog_hints(Path(database_path).with_name("catalog.json"),now) if tracked and database_path else {}
    available=[]
    reference=defaultdict(list)
    known_dates={}
    for lid,stamp in db.execute("""SELECT id,json_extract(data,'$.published_at') FROM details
            WHERE json_extract(data,'$.published_at') IS NOT NULL ORDER BY run"""):
        known_dates[lid]=stamp
    target_turns={(r[0],r[1]):r[2] for r in db.execute("SELECT category,target,turn FROM turns")}
    last=dict(db.execute("SELECT category,max(turn) FROM turns GROUP BY category"))
    cover = tracked and any((position+i)%len(SLOTS)==14 for i in range(width))
    reads = {}
    if cover:
        reads = {(t,rf):n for t,rf,n in db.execute("""SELECT target,rf,count(*) FROM presence p
            WHERE misses=0 AND unixepoch(last_seen)>=? AND EXISTS(
                SELECT 1 FROM details d WHERE d.id=p.id AND unixepoch(d.at)>=?)
            GROUP BY target,rf""", (now-86400,now-86400))}
    for row in db.execute("""SELECT i.*,q.since,q.origin,l.target,l.category,
        EXISTS(SELECT 1 FROM details d WHERE d.id=i.id AND d.run=?) done,
        EXISTS(SELECT 1 FROM parse_delays p WHERE p.id=i.id AND p.until>?) delayed
        FROM inbox i JOIN qualified q USING(id) JOIN lanes l USING(id) ORDER BY i.rowid""",(run,now)):
        raw=json.loads(row["raw"])
        category=row["category"]
        title=raw.get("title") or ""
        guess=suggest(title)
        if category=="other" or guess in ("accessory","system"):
            category=guess
        risk,kit,amounts=preview(title,raw.get("excerpt") or "")
        if kit and not risk and category not in ("accessory","system"):
            category="bundle"
        group=row["target"] if row["matched"] else row["source"]
        model=price_group(category,group,title) if row["matched"] and not risk and not kit and len(amounts)<2 else None
        comparable=bool(model)
        key=(category,model)
        try:
            price=int(offer_price(raw.get("price")) or 0)
        except (ValueError,TypeError):
            price=0
        if price>0 and comparable:
            reference[key].append(price)
        if row["done"] or row["id"] in attempted or row["delayed"] or row["failed"]==run:
            continue
        lid=row["id"]
        observed=freshness(None,None,row["at"])
        refresh=bool(row["checked"] and not row["failed"])
        changed=freshness(None,None,changes.get(lid)) if lid in changes else 0
        recent=now-86400<=observed<=now
        if tracked:
            recent=recent and lid in visible and now-86400<=freshness(None,None,visible[lid])<=now
        changed_at=changed
        changed=bool(recent and row["checked"]<changed_at<=observed and not row["failed"])
        hint=hints.get(lid)
        hours=hint[2] if hint and hint[:2]==(title,price) else (24 if tracked and comparable else 168)
        deadline=row["checked"]+hours*3600
        priority=0 if changed or not refresh else WINDOWS[hours][0]
        if priority==0:
            hours=0
            deadline=changed_at if changed else observed
        if refresh:
            if not recent or unavailable.get(lid,"")>=row["at"]:
                continue
            if not changed and now<deadline:
                continue
        stamp=(freshness(None,None,known_dates.get(row["id"])) or
               freshness(raw.get("published"),row["at"],row["since"]) or 0)
        last_seen=freshness(None,None,row["at"]) or now
        stale=missed.get(row["id"],0)>0 or last_seen<now-86400
        evidence=reads.get((row["source"], int(row["origin"]=="rf")),0)
        available.append(dict(row,stale=stale,category=category,target=group,key=key,stamp=stamp,
                              route_reads=evidence,route_risk=bool(risk),
                              price=price,comparable=comparable,refresh=refresh,changed=changed,
                              deadline=deadline,priority=priority,interval_hours=hours))
    typical={key:median(prices) for key,prices in reference.items() if len(prices)>=5}
    # Preserve the untracked legacy policy.
    if not tracked and any(not x["failed"] and not x["refresh"] for x in available):
        available=[x for x in available if not x["refresh"]]
    selected=[]
    for offset in range(width):
        if not available:
            break
        slot=SLOTS[(position+offset)%len(SLOTS)]
        fresh=[x for x in available if not x["failed"] and not x["refresh"]]
        pool=[x for x in fresh if x["category"] not in ("accessory","system")]
        # Reserve one existing price slot for price changes, and one
        # slot for oldest-first backlog. Never increase width or cadence.
        phase=(position+offset)%len(SLOTS)
        if tracked and phase==6 and any(x["changed"] for x in available):
            pool=[x for x in available if x["changed"]]
            slot="changed"
        elif tracked and phase in (2,8,12,17):
            # Reassign existing turns only. Keep fresh, oldest-unread,
            # oldest-refresh and retry turns independent of this ranking.
            pool=[x for x in available if (x["changed"] or x["refresh"] and x["priority"]<=3)]
            # A constant stream of changed prices must not consume all timed reads.
            if phase in (2,12):
                timed=[x for x in pool if x["refresh"] and not x["changed"]]
                if phase==2:
                    strict=[x for x in timed if x["interval_hours"]==18]
                    timed=strict or timed
                pool=timed or pool
            slot="adaptive"
            if not pool:
                pool=fresh
                slot="fresh"
        elif cover and phase==14:
            # Use one fresh turn in twenty for recent routes with fewer
            # than three successful reads. Keep all dedicated turns intact.
            sparse=[x for x in pool if not x["stale"] and not x["route_risk"]
                    and x["route_reads"]<3 and x["id"] in visible and x["source"]]
            if sparse:
                pool=sparse
                slot="coverage"
        elif tracked and phase==16:
            pool=fresh
            slot="backlog"
        elif slot=="review":
            pool=[x for x in available if x["failed"]]
        elif slot=="refresh":
            pool=[x for x in available if x["refresh"]]
        elif slot in ("gpu","bundle"):
            pool=[x for x in fresh if x["category"]==slot]
        elif slot=="other":
            pool=[x for x in fresh if x["category"] not in ("gpu","bundle","other","system","accessory")]
        elif slot=="price":
            pool=[x for x in fresh if x["comparable"] and x["price"]>0 and x["key"] in typical
                  and x["category"] not in ("other","system","accessory")]
        if not pool:
            pool=fresh or [x for x in available if x["failed"]] or available
            slot="backlog"
        # Reserve backlog slots for older listings so they are not starved.
        if slot not in ("review","backlog","other") and any(not x["stale"] for x in pool):
            pool=[x for x in pool if not x["stale"]]
        def rank(x):
            age=now-x["stamp"]
            band=sum(age>hours*3600 for hours in (1,3,12,24))
            if slot=="adaptive":
                return (x["priority"],x["deadline"],x["since"])
            if slot=="changed":
                return (x["since"],)
            if slot=="coverage":
                return (x["route_reads"],not x["matched"],target_turns.get((x["category"],x["target"]),0),
                        -x["stamp"],x["since"])
            if slot=="backlog" and tracked:
                return (x["since"],)
            if slot=="price":
                return (x["price"]/typical[x["key"]],-x["stamp"])
            if slot=="fresh":
                return (band,x["category"]!="gpu",-x["stamp"])
            if slot in ("refresh","review"):
                return (x["checked"],)
            return (last.get(x["category"],0),target_turns.get((x["category"],x["target"]),0),x["since"])
        job=min(pool,key=rank)
        available.remove(job)
        last[job["category"]]=max(last.values(),default=0)+1
        target_turns[job["category"],job["target"]]=last[job["category"]]
        job["slot"]=slot
        selected.append(job)
    return selected
