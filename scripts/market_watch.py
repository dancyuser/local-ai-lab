"""Offline, append-only public Avito listing event validation and price triage.
No network, seller contact, purchase, or canonical optimizer promotion.
"""
import argparse,json,re,math
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime,timedelta,timezone
from statistics import median
ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/"marketplace/watch"
FIELDS=set("url observed_at target sku_key region condition identity availability price_rub price_basis quantity delivery_rub extras_rub flags".split())
FLAGS={"prepayment_outside_platform","sku_conflict","known_fault","overheat_reported","refuses_verification","return_unknown","few_reviews","stock_unknown","modified","repair_history_unknown","price_basis_unknown","seller_test_only","bundle_contents_unknown","ecc_unverified","compatibility_unknown","used_psu"}
HARD={"prepayment_outside_platform","sku_conflict","known_fault","overheat_reported"}
def policy():return json.loads((DIR/"targets.json").read_text(encoding="utf-8"))
def utc(s):
    if not isinstance(s,str):raise ValueError("timestamp")
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None or t.utcoffset() is None:raise ValueError("timezone required")
    return t.astimezone(timezone.utc)
def canonical(url):
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc not in ("www.avito.ru","avito.ru") or u.query or u.fragment:raise ValueError("canonical public listing URL only")
    if not re.fullmatch(r"/[a-zA-Z0-9_\-/]+_[0-9]{6,15}",u.path) or "//" in u.path:raise ValueError("listing path")
    return u.path.rsplit("_",1)[1]
def int_or_null(v,positive=False):
    if v is not None and (type(v) is not int or v<(1 if positive else 0)):raise ValueError("integer or null")
def validate(row,p,now=None):
    if set(row)!=FIELDS:raise ValueError("strict schema; no seller or raw text")
    canonical(row["url"]);at=utc(row["observed_at"])
    if now is not None and at>now:raise ValueError("future observation")
    targets={x["id"]:x for x in p["targets"]}
    if row["target"] not in targets:raise ValueError("unknown target")
    if not isinstance(row["sku_key"],str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.+-]{0,119}",row["sku_key"]):raise ValueError("normalized SKU key")
    for k,allowed in {"region":{"spb","lenoblast","other_rf"},"condition":{"new","used","refurbished","defective","unknown"},"identity":{"exact","ambiguous"},"availability":{"listed","reserved","removed","unknown"},"price_basis":{"unit","lot","unknown"}}.items():
        if row[k] not in allowed:raise ValueError(k)
    for k in ("price_rub","quantity","delivery_rub","extras_rub"):int_or_null(row[k],k in ("price_rub","quantity"))
    if not isinstance(row["flags"],list) or len(set(row["flags"]))!=len(row["flags"]) or not set(row["flags"])<=FLAGS:raise ValueError("flags")
    if row["price_basis"]=="unknown" and row["quantity"] is not None:raise ValueError("unknown basis cannot assert quantity")
    if row["price_basis"]!="unknown" and row["quantity"] is None:raise ValueError("explicit quantity required")
    if row["condition"]=="defective" and "known_fault" not in row["flags"]:raise ValueError("defective requires flag")
    if row["target"]=="psu-1000" and row["condition"] in ("used","refurbished") and "used_psu" not in row["flags"]:raise ValueError("used PSU requires flag")
    return row
def signature(r):return {k:r[k] for k in FIELDS-{"observed_at","url","flags"}}|{"flags":sorted(r["flags"])}
def validate_history(rows,p,now=None):
    latest={};seen=set()
    for r in rows:
        validate(r,p,now);lid=canonical(r["url"]);at=utc(r["observed_at"])
        k=(lid,at)
        if k in seen:raise ValueError("duplicate listing/time")
        if lid in latest:
            prev=latest[lid]
            if at<=utc(prev["observed_at"]):raise ValueError("nonmonotone history")
            if signature(prev)==signature(r):raise ValueError("unchanged event")
        seen.add(k);latest[lid]=r
    return latest
def asking_total(r):
    if r["price_rub"] is None or r["quantity"] is None:return None
    if r["price_basis"]=="lot":return r["price_rub"]
    if r["price_basis"]=="unit":return r["price_rub"]*r["quantity"]
    return None
def delivered(r):
    total=asking_total(r)
    if total is None or r["delivery_rub"] is None or r["extras_rub"] is None:return None
    return total+r["delivery_rub"]+r["extras_rub"]
def cohort(r):return (r["target"],r["sku_key"],r["region"],r["condition"],r["quantity"])
def comparable(r,now,p):
    return (r["identity"]=="exact" and r["condition"] in ("new","used","refurbished") and r["availability"]=="listed" and asking_total(r) is not None and not HARD.intersection(r["flags"]) and "modified" not in r["flags"] and timedelta(0)<=now-utc(r["observed_at"])<=timedelta(days=p["baseline_days"]))
def triage(history,batch,p,now):
    latest=validate_history(history,p,now);previous=dict(latest)
    events=[];alerts=[];coverage={"received":len(batch),"unchanged":0,"changed":0,"new":0}
    # At most one observation per listing per scan. A blocked scan must not synthesize removals.
    if len({canonical(r["url"]) for r in batch})!=len(batch):raise ValueError("duplicate listing in batch")
    for r in batch:
        validate(r,p,now);lid=canonical(r["url"]);prev=latest.get(lid)
        if prev and utc(r["observed_at"])<=utc(prev["observed_at"]):raise ValueError("out-of-order scan")
        if prev and signature(prev)==signature(r):
            coverage["unchanged"]+=1
        else:
            events.append(r);coverage["changed" if prev else "new"]+=1
        latest[lid]=r
    for r in events:
        lid=canonical(r["url"]);prev=previous.get(lid)
        if not comparable(r,now,p) or r["availability"]!="listed" or r["condition"]=="defective":continue
        vals=[asking_total(o) for key,o in latest.items() if key!=lid and cohort(o)==cohort(r) and comparable(o,now,p)]
        base=median(vals) if len(vals)>=p["min_distinct_comparables"] else None
        ask=asking_total(r);drop=None
        if prev and cohort(prev)==cohort(r) and comparable(prev,now,p):
            old=asking_total(prev);drop=1-ask/old
        disc=1-ask/base if base else None
        reasons=[]
        if disc is not None and disc>=p["discount_bps"]/10000:reasons.append("below_recent_asking_median")
        if drop is not None and drop>=p["price_drop_bps"]/10000:reasons.append("own_asking_price_drop")
        if not reasons:continue
        blockers=sorted(set(r["flags"])|({"delivered_cost_unknown"} if delivered(r) is None else set()))
        alerts.append({"url":r["url"],"observed_at":r["observed_at"],"target":r["target"],"asking_total_rub":ask,"known_delivered_total_rub":delivered(r),"comparable_listings":len(vals),"asking_median_rub":base,"discount_vs_asking_median":disc,"drop_vs_previous_asking":drop,"reasons":reasons,"review_flags":blockers,"priority":"review" if blockers else "price_candidate","purchase_ready":False})
    validate_history(history+events,p,now)
    return {"events":events,"alerts":alerts,"coverage":coverage,"baseline_scope":"Distinct latest observed listings in exact SKU/region/condition/quantity cohort; asking not sold; no price prediction or verified stock.","purchase_ready":False}
def loss_stress(delivered_rub,refund_rub,salvage_rub,replacement_rub):
    for v in (delivered_rub,refund_rub,salvage_rub,replacement_rub):int_or_null(v)
    if any(v is None for v in (delivered_rub,refund_rub,salvage_rub,replacement_rub)):return {"unrecovered_loss_rub":None,"total_to_replace_rub":None,"probability":None}
    if refund_rub+salvage_rub>delivered_rub:raise ValueError("refund + salvage exceeds original cost")
    loss=delivered_rub-refund_rub-salvage_rub
    return {"unrecovered_loss_rub":loss,"total_to_replace_rub":loss+replacement_rub,"probability":None}
def read_lines(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
def check_policy(p):
    ids={x["id"] for x in json.loads((ROOT/"hardware/registry.json").read_text(encoding="utf-8"))}
    if p["schema"]!=1 or len({x["id"] for x in p["targets"]})!=len(p["targets"]) or any(not set(x["hardware_ids"])<=ids for x in p["targets"]):raise ValueError("policy references")
    if p["primary_gpu_count"]!=2 or p["min_distinct_comparables"]<5:raise ValueError("policy")
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("command",choices=["validate","triage"]);parser.add_argument("--batch",type=Path);parser.add_argument("--history",type=Path,default=DIR/"observations.jsonl");parser.add_argument("--as-of");parser.add_argument("--out",type=Path)
    a=parser.parse_args();p=policy();check_policy(p);now=utc(a.as_of) if a.as_of else datetime.now(timezone.utc);history=read_lines(a.history)
    if a.command=="validate":print(json.dumps({"targets":len(p["targets"]),"events":len(history),"distinct_listings":len(validate_history(history,p,now)),"live_collection":False}))
    else:
        if not a.batch or not a.out:parser.error("triage requires --batch and --out")
        result=triage(history,read_lines(a.batch),p,now)
        a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open("x",encoding="utf-8") as o:json.dump(result,o,indent=2,allow_nan=False)
        print(json.dumps({**result["coverage"],"alerts":len(result["alerts"])}))
