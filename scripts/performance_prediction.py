"""Offline, evidence-scoped prediction pilot. Never certifies an unseen host."""
import argparse
import hashlib
import json
import math
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median
from platform_cohorts import platform_rows,eligible_basalt,COHORT
from qualification import canonical,interpolate
from stage2 import bind_raw,load

ROOT=Path(__file__).resolve().parents[1]
TARGETS={"decode":"tok/s","prefill":"tok/s","ttft":"s","total_time":"s",
         "per_stream_decode":"tok/s","aggregate_decode":"tok/s","wall_joules":"J"}
def known(x):return x is not None and x!=""
def positive(x):return type(x) in (int,float) and math.isfinite(x) and x>0
def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def groups(runs,systems):
    # Union conservative leakage groups across source/campaign, equal reported configuration,
    # canonical link, explicit experiment ID. NOT a dedup or a verified physical host identity.
    parent={r["id"]:r["id"] for r in runs}
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    def merge(a,b):
        a,b=find(a),find(b)
        if a!=b:parent[max(a,b)]=min(a,b)
    seen={}
    for r in runs:
        m=json.loads(r["metadata"])
        keys=[("system",r["system_id"])]
        sig=systems.get(r["system_id"])
        if sig:keys.append(("signature",sig))
        if m.get("campaign_id"):keys.append(("campaign",r["source_id"],m["campaign_id"]))
        if m.get("primary_experiment_id"):keys.append(("experiment",m["primary_experiment_id"]))
        if r["permalink"]:keys.append(("url",canonical(r["permalink"])))
        # A known shared laboratory may report many distinct configurations/campaign paths.
        if r["source_id"]=="v100-vllm-matrix":keys.append(("known_lab","v100-vllm-matrix"))
        for k in keys:
            if k in seen:merge(r["id"],seen[k])
            else:seen[k]=r["id"]
    return {k:find(k) for k in parent}

def feature_rows(db):
    db.row_factory=sqlite3.Row
    runs={r["id"]:dict(r) for r in db.execute("SELECT * FROM benchmark_runs")}
    systems={r["id"]:json.loads(r["metadata"]).get("configuration_signature") for r in db.execute("SELECT id,metadata FROM systems")}
    group=groups(list(runs.values()),systems)
    # Exact binding ledger is reused; staging never becomes a second target row.
    bound,_=bind_raw(db,load("raw-bindings-stage2.json")["bindings"])
    bound_ids=Counter(r["run_id"] for r in bound if r["run_id"])
    gpu=defaultdict(list)
    for row in db.execute("SELECT system_id,ordinal,name,vram_gib,power_limit_w,pcie,h2d_gbps,numa FROM gpu_devices ORDER BY system_id,ordinal"):
        d=dict(row);gpu[d.pop("system_id")].append(d)
    extra={r["id"]:dict(r) for r in db.execute("""SELECT s.id,mc.channels,mc.speed_mts FROM systems s JOIN memory_configs mc ON s.memory_id=mc.id""")}
    engines={r["id"]:r["backend"] for r in db.execute("SELECT id,backend FROM engine_builds")}
    failures=Counter(r["run_id"] for r in db.execute("SELECT DISTINCT run_id FROM benchmark_failures WHERE count>0"))
    for p in platform_rows(db):
        r=runs[p["run_id"]];m=json.loads(r["metadata"])
        blockers=[]
        if p["status"]!="reported" or p["evidence_class"] not in ("A","B","C"):blockers.append("status_or_evidence")
        if TARGETS.get(p["metric"])!=p["unit"] or not positive(p["value"]):blockers.append("target_scope")
        if p["gpu_count"] is None or any(x["vram_gib"] is None for x in gpu[p["system_id"]]):blockers.append("topology_or_vram")
        for k in ("cpu","ram_gib","model","quant","kv","engine_version","commit_sha","protocol"):
            if not known(p[k]):blockers.append("missing_"+k)
        if not positive(p["actual_tokens"]):blockers.append("actual_context_unknown")
        if not known(p["cache_state"]):blockers.append("cache_unknown")
        if failures[p["run_id"]]:blockers.append("run_contains_failures")
        # A reported revision isn't a verified artifact hash, and system IDs aren't physical host IDs.
        strict=blockers+["physical_host_unverified","artifact_runtime_binding_unverified","task_quality_unverified"]
        devices=gpu[p["system_id"]]
        yield {"metric_id":fingerprint([p["run_id"],p["workload"],p["metric"]]),"run_id":p["run_id"],
               "source_id":p["source_id"],"source_path":p["source_path"],"source_revision":r["revision"],
               "source_blob_sha":r["blob_sha"],"permalink":p["permalink"],"campaign_id":m.get("campaign_id"),
               "leakage_group":group[p["run_id"]],"physical_host_id":None,"system_id":p["system_id"],
               "configuration_signature":systems[p["system_id"]],"cpu":p["cpu"],"cpu_sockets":p["cpu_sockets"],
               "ram_gib":p["ram_gib"],"ram_gbps":p["ram_gbps"],"ram_channels":extra[p["system_id"]]["channels"],
               "ram_speed_mts":extra[p["system_id"]]["speed_mts"],"os":p["os"],"storage":p["storage"],
               "devices":devices,"gpu_count":p["gpu_count"],"gpu_names":p["gpu_names"],
               "vram_gib_reported_total":p["vram_gib_reported_total"],"gpu_power_limit_w_total":p["gpu_power_limit_w_total"],
               "model":p["model"],"quant":p["quant"],"artifact_revision":p["artifact_revision"],"artifact_sha256":None,
               "engine":p["engine"],"engine_version":p["engine_version"],"commit_sha":p["commit_sha"],
               "backend":engines[r["engine_id"]],"protocol":p["protocol"],"thinking":r["thinking"],"kv":p["kv"],
               "context_tokens":p["context_tokens"],"target_tokens":p["target_tokens"],"actual_tokens":p["actual_tokens"],
               "cache_state":p["cache_state"],"workload":p["workload"],"metric":p["metric"],"unit":p["unit"],
               "value":p["value"],"sample_n":p["sample_n"],"evidence_class":p["evidence_class"],"status":p["status"],
               "comparison_scope":p["comparison_scope"],"output_cap_tokens":None,"task_quality":None,"concurrency_verified":None,"actual_wall_power_w":None,"raw_bound_members_in_run":bound_ids[p["run_id"]],
               "field_blockers":blockers,"training_blockers":strict,"training_eligible":False,
               "basalt_descriptive_eligible":eligible_basalt(p) and positive(p["value"]) and not failures[p["run_id"]]}

def grouped_baseline(rows):
    cohorts=defaultdict(lambda:defaultdict(list))
    for r in rows:
        if r["basalt_descriptive_eligible"]:
            cohorts[tuple(r[k] for k in COHORT)][r["leakage_group"]].append(r["value"])
    result=[]
    for key,g in sorted(cohorts.items(),key=lambda item:str(item[0])):
        vals={k:median(v) for k,v in g.items()}
        entry={**dict(zip(COHORT,key)),"groups":len(vals),"reports_or_metrics":sum(map(len,g.values())),
               "estimate":None,"mdape":None,"max_ape":None,"observed_range":None,"status":"abstain_insufficient_groups",
               "physical_host_holdout":False,"calibrated_interval":False}
        if len(vals)>=3:
            errors=[abs(median([v for h,v in vals.items() if h!=k])-y)/y for k,y in vals.items()]
            entry.update(mdape=median(errors),max_ape=max(errors),observed_range=[min(vals.values()),max(vals.values())])
            if entry["mdape"]<=.25 and entry["max_ape"]<=.5:
                entry.update(status="descriptive_screen_pass",estimate=median(vals.values()))
            else:entry["status"]="abstain_high_error"
        result.append(entry)
    return result

def curves(rows):
    # Reuse log-context interpolation from qualification.py; restrict to a single exact
    # report arm with fresh actual context, positive values, and no mixed duplicate points.
    import re
    g=defaultdict(list)
    for r in rows:
        match=re.fullmatch(r"(.*?)synthetic_(\d+)",r["workload"])
        if (r["source_id"]=="strata" and match and r["status"]=="reported" and r["metric"] in ("decode","prefill","ttft")
            and r["cache_state"]=="fresh" and positive(r["actual_tokens"]) and positive(r["value"])
            and "run_contains_failures" not in r["field_blockers"]):
            g[(r["run_id"],match[1],r["metric"])].append((r["actual_tokens"],r["value"]))
    out=[]
    for (rid,arm,metric),pts in sorted(g.items()):
        pts=sorted(pts)
        if len(pts)<3 or len(set(n for n,v in pts))!=len(pts):continue
        errs=[abs(interpolate(pts[:i]+pts[i+1:],n)-v)/v for i,(n,v) in enumerate(pts) if 0<i<len(pts)-1]
        out.append({"run_id":rid,"arm":arm,"metric":metric,"points":pts,"mdape":median(errs),"max_ape":max(errs),
                    "status":"descriptive_screen_pass" if median(errs)<=.25 and max(errs)<=.5 else "abstain_high_error",
                    "same_report_only":True,"calibrated_interval":False})
    return out

def predict_context(curve,target):
    if not positive(target):raise ValueError("positive context")
    est=interpolate(curve["points"],target) if curve["status"]=="descriptive_screen_pass" else None
    return {"estimate":est,"status":"same_report_interpolation_only" if est is not None else "abstain",
            "new_host_prediction":False,"calibrated_interval":False}

def roofline(resources):
    # Each entry represents one physical resource with explicit per-output-token demand.
    # Independent maximum assumes perfect overlap; sum is a serial model, not a measured bound.
    names=set();times={};unknown=[]
    for r in resources:
        name=r["name"]
        if not isinstance(name,str) or not name or name in names:raise ValueError("unique resource names")
        names.add(name)
        if r["unit"] not in ("byte","flop"):raise ValueError("unit")
        demand=r["demand_per_output_token"];capacity=r["capacity_per_s"]
        if demand is None or capacity is None:unknown.append(name);continue
        if type(demand) not in (int,float) or not math.isfinite(demand) or demand<0 or not positive(capacity):
            raise ValueError("invalid demand/capacity")
        if r["capacity_basis"] not in ("nominal","measured_microbenchmark","assumed"):raise ValueError("capacity basis")
        times[name]=demand/capacity
    largest=max(times.values(),default=0)
    total=sum(times.values())
    return {"seconds_per_token_by_resource":times,"unknown_resources":unknown,
            "dominant_modeled_resource":max(times,key=times.get) if largest else None,
            "ideal_overlap_modeled_tps":1/largest if largest else None,
            "serial_modeled_tps":1/total if total else None,"prediction":None,
            "scope":"conditional_resource_model_not_real_throughput_or_guaranteed_bound",
            "input_demand_assumed":True,"complete":bool(times) and not unknown}

def build(dbpath,out):
    out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows=list(feature_rows(db))
    if len({r["metric_id"] for r in rows})!=len(rows):raise ValueError("duplicate metric identity")
    baseline=grouped_baseline(rows);context=curves(rows)
    lab_groups={r["leakage_group"] for r in rows if r["source_id"]=="v100-vllm-matrix"}
    if len(lab_groups)>1:raise ValueError("known V100 lab split across leakage groups")
    def write(name,data):
        (out/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    with (out/"features.jsonl").open("w",encoding="utf-8") as f:
        for r in rows:f.write(json.dumps(r,ensure_ascii=False,allow_nan=False,sort_keys=True)+"\n")
    write("grouped_basalt.json",baseline);write("context_curves.json",context)
    # A separately consumable, empty-by-policy training file is deliberate, not a fabricated sample.
    (out/"training.jsonl").write_text("".join(json.dumps(r,allow_nan=False)+"\n" for r in rows if r["training_eligible"]),encoding="utf-8")
    result={"metrics":len(rows),"runs":len({r["run_id"] for r in rows}),"leakage_groups":len({r["leakage_group"] for r in rows}),
            "known_v100_lab_groups":len(lab_groups),"training_eligible":sum(r["training_eligible"] for r in rows),"field_blockers":dict(Counter(x for r in rows for x in r["field_blockers"])),
            "training_blockers":dict(Counter(x for r in rows for x in r["training_blockers"])),
            "basalt_screen_rows":sum(r["basalt_descriptive_eligible"] for r in rows),
            "basalt_cohorts":len(baseline),"basalt_states":dict(Counter(r["status"] for r in baseline)),
            "context_curves":len(context),"context_states":dict(Counter(r["status"] for r in context)),
            "new_host_predictor":"abstain_no_verified_training_groups","verified_physical_hosts":0}
    write("summary.json",result)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    b=sub.add_parser("build");b.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");b.add_argument("--out",type=Path,default=ROOT/"out/prediction")
    s=sub.add_parser("roofline");s.add_argument("--scenario",type=Path,required=True)
    q=sub.add_parser("context");q.add_argument("--curves",type=Path,default=ROOT/"out/prediction/context_curves.json");q.add_argument("--run-id",required=True);q.add_argument("--arm",default="");q.add_argument("--metric",choices=["decode","prefill","ttft"],required=True);q.add_argument("--tokens",type=int,required=True)
    a=p.parse_args()
    if a.cmd=="build":result=build(a.db,a.out)
    elif a.cmd=="roofline":result=roofline(json.loads(a.scenario.read_text(encoding="utf-8"))["resources"])
    else:
        rows=json.loads(a.curves.read_text(encoding="utf-8"))
        found=[r for r in rows if (r["run_id"],r["arm"],r["metric"])==(a.run_id,a.arm,a.metric)]
        result=predict_context(found[0],a.tokens) if len(found)==1 else {"estimate":None,"status":"abstain_no_unique_curve"}
    print(json.dumps(result,indent=2,allow_nan=False))
