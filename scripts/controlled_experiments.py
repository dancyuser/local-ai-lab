"""Plan manual paired experiments, evaluate paired screening results. Never changes settings."""
import argparse
import hashlib
import json
import math
import random
from statistics import median
from pathlib import Path

CONTROLS={"host_id","model_artifact_sha256","runtime_build","workload_sha256","sampling","actual_prompt_tokens",
          "output_cap","cache_policy","concurrency","gpu_layout","ram_layout","power_policy","kv_format","draft_config",
          "quantization","telemetry_method","thermal_policy"}
FACTORS={"actual_prompt_tokens","gpu_layout","ram_layout","power_policy","kv_format","draft_config","quantization","concurrency"}

def stable(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def plan(a,b,factor,pairs=4,seed=42):
    if set(a)!=CONTROLS or set(b)!=CONTROLS or factor not in FACTORS:raise ValueError("complete fixed controls required")
    if any(v is None or v=="" or v=={} or v==[] for cfg in (a,b) for v in cfg.values()):raise ValueError("unknown controls")
    for cfg in (a,b):
        for k in ("model_artifact_sha256","workload_sha256"):
            h=cfg[k]
            if not isinstance(h,str) or len(h)!=64 or any(c not in "0123456789abcdef" for c in h):
                raise ValueError("invalid artifact/workload hash")
    diff={k for k in a if a[k]!=b[k]}
    # Model bytes must also change for a quantization experiment; no causal claim unless model family and dataset held fixed.
    allowed={factor}
    if factor=="quantization":allowed.add("model_artifact_sha256")
    if factor=="actual_prompt_tokens":allowed.add("workload_sha256")
    if factor not in diff or not diff<=allowed:raise ValueError("uncontrolled factor change")
    if any(type(c[k]) is not int or c[k]<=0 for c in (a,b) for k in ("actual_prompt_tokens","output_cap","concurrency")):raise ValueError("invalid numeric controls")
    if not 4<=pairs<=30 or pairs%2:raise ValueError("even paired blocks 4..30")
    orders=["AB"]*(pairs//2)+["BA"]*(pairs//2)
    random.Random(seed).shuffle(orders)
    manifest={"factor":factor,"conditions":{"A":a,"B":b},"seed":seed,"pairs":pairs,
              "blocks":[{"block":i,"order":s} for i,s in enumerate(orders)],
              "execution":"manual_only","requires_circuit_and_resource_review":True}
    return {**manifest,"plan_sha256":stable(manifest)}

def evaluate(p,rows,metric,quality_floor=.9):
    if not 0<=quality_floor<=1:raise ValueError("quality floor")
    m=dict(p);key=m.pop("plan_sha256")
    if stable(m)!=key:raise ValueError("plan hash mismatch")
    expected={(i,arm) for i in range(p["pairs"]) for arm in ("A","B")}
    actual={}
    failures=[]
    for r in rows:
        k=(r["block"],r["arm"])
        if k not in expected or k in actual or r["plan_sha256"]!=key:raise ValueError("unexpected or duplicate result")
        if r["controls_sha256"]!=stable(p["conditions"][k[1]]):raise ValueError("control hash mismatch")
        actual[k]=r
    if set(actual)!=expected:raise ValueError("incomplete blocks")
    previous_end=None
    for block in p["blocks"]:
        for arm in block["order"]:
            r=actual[(block["block"],arm)]
            start,end=r.get("start_unix_s"),r.get("end_unix_s")
            if any(type(v) not in (int,float) or not math.isfinite(v) for v in (start,end)) or start>=end or (previous_end is not None and start<previous_end):
                raise ValueError("actual execution order or timestamps invalid")
            previous_end=end
    for k,r in actual.items():
        v=r.get(metric);q=r.get("quality")
        if r.get("actual_prompt_tokens")!=p["conditions"][k[1]]["actual_prompt_tokens"]:
            failures.append(list(k))
            continue
        if r.get("status")!="complete" or type(q) not in (int,float) or not math.isfinite(q) or not quality_floor<=q<=1 or type(v) not in (int,float) or not math.isfinite(v) or v<=0:
            failures.append(list(k))
    ratios=[] if failures else [actual[(i,"B")][metric]/actual[(i,"A")][metric] for i in range(p["pairs"])]
    return {"status":"quality_or_measurement_gate_failed" if failures else "paired_descriptive_only",
            "metric":metric,"pairs":p["pairs"],"failed_arms":failures,"median_b_over_a":median(ratios) if ratios else None,
            "min_ratio":min(ratios) if ratios else None,"max_ratio":max(ratios) if ratios else None,
            "causal_effect_verified":False,"predictor_training_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--conditions",type=Path)
    p.add_argument("--factor",choices=sorted(FACTORS))
    p.add_argument("--pairs",type=int,default=4)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--plan",type=Path)
    p.add_argument("--results",type=Path)
    p.add_argument("--metric",default="native_decode_tps")
    a=p.parse_args()
    def read(p):return json.loads(p.read_text(encoding="utf-8"))
    if a.plan and a.results:result=evaluate(read(a.plan),read(a.results),a.metric)
    elif a.conditions and a.factor:
        c=read(a.conditions);result=plan(c["A"],c["B"],a.factor,a.pairs,a.seed)
    else:p.error("provide --conditions --factor or --plan --results")
    print(json.dumps(result,indent=2,allow_nan=False))
