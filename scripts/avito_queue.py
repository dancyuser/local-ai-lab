"""Priority policy for the local inbox. Category guesses are routing hints only."""
from collections import defaultdict
import json
import re
from statistics import median
import time

from avito_flow import freshness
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
    now=time.time() if now is None else now
    tracked=db.execute("SELECT 1 FROM sqlite_master WHERE name='presence'").fetchone()
    missed=dict(db.execute("SELECT id,min(misses) FROM presence GROUP BY id")) if tracked else {}
    available=[]
    reference=defaultdict(list)
    known_dates={}
    for lid,stamp in db.execute("""SELECT id,json_extract(data,'$.published_at') FROM details
            WHERE json_extract(data,'$.published_at') IS NOT NULL ORDER BY run"""):
        known_dates[lid]=stamp
    target_turns={(r[0],r[1]):r[2] for r in db.execute("SELECT category,target,turn FROM turns")}
    last=dict(db.execute("SELECT category,max(turn) FROM turns GROUP BY category"))
    for row in db.execute("""SELECT i.*,q.since,l.target,l.category,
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
            price=int(raw.get("price") or 0)
        except (ValueError,TypeError):
            price=0
        if price>0 and comparable:
            reference[key].append(price)
        if (row["done"] and row["checked"]) or row["delayed"] or row["failed"]==run:
            continue
        # Recheck after a week only if the listing is still visible in a recent search.
        refresh=bool(row["checked"] and not row["failed"])
        if refresh and (tracked or row["checked"]>now-7*86400 or freshness(None,None,row["at"])<now-86400):
            continue
        stamp=(freshness(None,None,known_dates.get(row["id"])) or
               freshness(raw.get("published"),row["at"],row["since"]) or 0)
        last_seen=freshness(None,None,row["at"]) or now
        stale=missed.get(row["id"],0)>0 or last_seen<now-86400
        available.append(dict(row,stale=stale,category=category,target=group,key=key,stamp=stamp,
                              price=price,comparable=comparable,refresh=refresh))
    typical={key:median(prices) for key,prices in reference.items() if len(prices)>=5}
    # Preserve review slots, but never spend a weekly refresh while any
    # previously uninspected or changed offer is eligible.
    if any(not x["failed"] and not x["refresh"] for x in available):
        available=[x for x in available if not x["refresh"]]
    selected=[]
    for offset in range(width):
        if not available:
            break
        slot=SLOTS[(position+offset)%len(SLOTS)]
        fresh=[x for x in available if not x["failed"] and not x["refresh"]]
        pool=[x for x in fresh if x["category"] not in ("accessory","system")]
        if slot=="review":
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
            pool=fresh or available
            slot="backlog"
        # Reserve backlog slots for older listings so they are not starved.
        if slot not in ("review","backlog","other") and any(not x["stale"] for x in pool):
            pool=[x for x in pool if not x["stale"]]
        def rank(x):
            age=now-x["stamp"]
            band=sum(age>hours*3600 for hours in (1,3,12,24))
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
