"""Descriptive two-GPU evidence index. No transfer across different GPU SKUs or reports."""
import re
from collections import Counter,defaultdict
from performance_prediction import feature_rows,positive
# Explicit conservative alias allowlist: VRAM and GPU name must both match.
ALIASES={
"H10":(12,r"(?:geforce )?rtx 3060(?: 12\s*(?:gb|gib))?"),
"H01":(24,r"(?:geforce )?rtx 3090(?: 24\s*(?:gb|gib))?"),
"H28":(16,r"(?:geforce )?rtx 4060\s*ti(?: 16\s*(?:gb|gib))?"),
"H02":(16,r"(?:geforce )?rtx 5060\s*ti(?: 16\s*(?:gb|gib))?"),
"H121":(16,r"(?:tesla )?v100[- ]pcie(?:[- ]16\s*(?:gb|gib))?"),
"H141":(24,r"(?:intel )?arc pro b60(?: 24\s*(?:gb|gib))?"),
"H18":(24,r"rtx a5000(?: 24\s*(?:gb|gib))?"),
"H29":(16,r"rtx a4000(?: 16\s*(?:gb|gib))?"),
"H30":(20,r"rtx a4500(?: 20\s*(?:gb|gib))?"),
"H19":(20,r"rtx 4000 ada(?: generation)?(?: 20\s*(?:gb|gib))?"),
"H11":(32,r"(?:tesla )?v100[- ]pcie(?:[- ]32\s*(?:gb|gib))?"),
"H15":(48,r"rtx a6000(?: 48\s*(?:gb|gib))?")}
def identity(device):
    name=" ".join(str(device.get("name") or "").lower().split()).removeprefix("nvidia ")
    for sku,(cap,pattern) in ALIASES.items():
        if device.get("vram_gib")==cap and re.fullmatch(pattern,name):return sku
    return None
def summarize(rows):
    pairs=defaultdict(list);unknown=Counter();dual_metrics=0;dual_runs=set()
    for r in rows:
        if r["gpu_count"]!=2 or len(r["devices"])!=2:continue
        dual_metrics+=1;dual_runs.add(r["run_id"])
        ids=[identity(d) for d in r["devices"]]
        if None in ids:
            for d,i in zip(r["devices"],ids):
                if i is None:unknown[str(d["name"])+" / "+str(d["vram_gib"])]+=1
            continue
        pair="+".join(sorted(ids));pairs[pair].append(r)
    results={}
    for pair,rs in sorted(pairs.items()):
        fresh=[r for r in rs if r["status"]=="reported" and r["evidence_class"] in ("A","B","C") and r["cache_state"]=="fresh" and positive(r["actual_tokens"]) and r["actual_tokens"]>=32768 and "run_contains_failures" not in r["field_blockers"] and r["metric"] in ("decode","prefill","ttft") and r["unit"]==("s" if r["metric"]=="ttft" else "tok/s") and positive(r["value"])]
        arms=defaultdict(dict)
        for r in fresh:arms[(r["run_id"],r["workload"],r["actual_tokens"])][r["metric"]]=r
        paired=[]
        for (run,workload,tokens),ms in sorted(arms.items()):
            if not {"decode","prefill"}<=ms.keys():continue
            p=ms["decode"]
            paired.append({k:p[k] for k in ("run_id","workload","actual_tokens","source_id","source_path","source_revision","source_blob_sha","permalink","leakage_group","cpu","ram_gib","model","quant","kv","engine","engine_version","commit_sha","devices")}|{"decode_tps":p["value"],"prefill_tps":ms["prefill"]["value"],"ttft_s":ms.get("ttft",{}).get("value"),"effective_context_verified":None,"measured_ac_w":None,"ranking_eligible":False})
        results[pair]={"metric_rows":len(rs),"runs":len({r["run_id"] for r in rs}),"leakage_groups":len({r["leakage_group"] for r in rs}),"fresh_32ki_plus_metrics":len(fresh),"paired_fresh_32ki_plus_arms":paired,"paired_fresh_256ki_plus_arms":sum(a["actual_tokens"]>=262144 for a in paired),"strict_training_rows":sum(r["training_eligible"] for r in rs),"scope":"Reported GPU SKU/name+VRAM matches only; other hardware, software, artifacts and actual quality may differ. No cross-host extrapolation."}
    return {"dual_gpu_metric_rows":dual_metrics,"dual_gpu_runs":len(dual_runs),"matched_metric_rows":sum(len(rs) for rs in pairs.values()),"unmatched_device_metric_mentions":dict(unknown),"pairs":results}
def from_db(db):return summarize(feature_rows(db))
