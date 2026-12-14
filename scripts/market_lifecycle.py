"""Historical offer freshness and candidate identity groups. No availability claims."""
import argparse
import json
from collections import Counter,defaultdict
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def audit(rows,as_of,ttl=7):
    if type(ttl) is not int or ttl<0:raise ValueError("ttl")
    if len({r["id"] for r in rows})!=len(rows):raise ValueError("duplicate market id")
    out=[];urls=defaultdict(list);sku=defaultdict(list)
    for r in rows:
        observed=date.fromisoformat(r["observed"]) if r.get("observed") else None
        age=(as_of-observed).days if observed else None
        lag=r.get("source_snapshot_age_days_approx")
        effective=age+lag if age is not None and type(lag) is int and lag>=0 else age
        state="unknown_date" if age is None else "future_date" if age<0 else "stale" if effective>ttl else "recent_historical_observation"
        price=r.get("price_rub")
        if r.get("url"):urls[r["url"]].append(r["id"])
        if r.get("hardware_ids"):
            sku[tuple(sorted(r["hardware_ids"]))].append(r["id"])
        out.append({"id":r["id"],"observed":r.get("observed"),"age_days":age,"source_lag_days_approx":lag,
                    "effective_age_days_approx":effective,"freshness":state,"historical_price_rub":price,
                    "decision":r.get("decision"),"availability_reported":r.get("availability"),
                    "current_stock_verified":False,"current_checkout_price_rub":None})
    return {"as_of":as_of.isoformat(),"ttl_days":ttl,"offers":out,
            "shared_url_candidates":[{"url":k,"offer_ids":v,"same_listing_verified":False} for k,v in sorted(urls.items()) if len(v)>1],
            "same_hardware_id_sets":[{"hardware_ids":list(k),"offer_ids":v,"same_listing_verified":False} for k,v in sorted(sku.items()) if len(v)>1],
            "summary":{"rows":len(out),"freshness":dict(Counter(r["freshness"] for r in out)),
                       "missing_price":sum(r["historical_price_rub"] is None for r in out),"verified_checkout":0},
            "scope":"Observation age is not stock. Shared URL or hardware ID set is not a deduplication decision; generic catalog URLs especially."}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--as-of",type=date.fromisoformat,default=date(2026,12,14));p.add_argument("--ttl",type=int,default=7);p.add_argument("--out",type=Path,default=ROOT/"out/market-lifecycle.json")
    a=p.parse_args();r=audit(json.loads((ROOT/"marketplace/registry.json").read_text(encoding="utf-8")),a.as_of,a.ttl)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({**r["summary"],"shared_url_candidates":len(r["shared_url_candidates"]),"same_hardware_groups":len(r["same_hardware_id_sets"])},indent=2))
