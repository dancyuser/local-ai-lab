"""Explicit memory-placement screening; never claims runtime compatibility."""
import argparse
import json
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
GIB=2**30
REQUIRED={"weights","kv","external_table","draft","architecture_state","runtime_buffers","reserve"}

def nonnegative(x):
    if type(x) is not int or x<0:
        raise ValueError("byte counts must be nonnegative integers or null")
    return x

def evaluate(scenario):
    pools=scenario["pools_bytes"]
    if not pools or any(not isinstance(k,str) or not k for k in pools):
        raise ValueError("explicit pools required")
    for cap in pools.values():
        if cap is not None:nonnegative(cap)
    components=scenario["components"]
    names=[c["name"] for c in components]
    if len(names)!=len(set(names)) or not REQUIRED<=set(names):
        raise ValueError("unique required components must be present")
    used={k:0 for k in pools}
    missing=[]
    for c in components:
        size=c["bytes"]
        placement=c["placement_bytes"]
        if size is None:
            if placement is not None:raise ValueError("unknown size requires unknown placement")
            missing.append(c["name"])
            continue
        nonnegative(size)
        if placement is None:
            missing.append(c["name"]+":placement")
            continue
        if not set(placement)<=pools.keys() or sum(nonnegative(v) for v in placement.values())!=size:
            raise ValueError("placement must conserve bytes; duplicates require explicit component")
        for k,v in placement.items():used[k]+=v
    over=[k for k,cap in pools.items() if cap is not None and used[k]>cap]
    unknown=missing+[k+":capacity" for k,v in pools.items() if v is None]
    context=scenario.get("context_tokens")
    if type(context) is not int or context<=0:raise ValueError("positive allocated context required")
    status="known_lower_bound_exceeds_pool" if over else "indeterminate" if unknown else "arithmetic_fit_only"
    return {"status":status,"context_tokens":context,"known_bytes_by_pool":used,
            "known_gib_by_pool":{k:v/GIB for k,v in used.items()},
            "headroom_bytes":{k:None if pools[k] is None else pools[k]-v for k,v in used.items()},
            "over_capacity_pools":over,"unknowns":unknown,"runtime_compatible":None,"purchase_ready":False}

def registry_scenario(quant,context,kv,gpu_gib,ram_gib,table):
    # Only the existing M02 GSQ-RCO and Strata main-KV facts, never generic architecture inference.
    models=json.loads((ROOT/"models/registry.json").read_text(encoding="utf-8"))
    profiles=json.loads((ROOT/"context/profiles.json").read_text(encoding="utf-8"))
    model=next(x for x in models if x["id"]=="M02")
    art=next((x for x in model["artifacts"] if x["quant"]==quant),None)
    if art is None or kv not in profiles["kv"]["main_kv_bytes_per_token"]:
        raise ValueError("unsupported registry quant/KV")
    if table not in ("bf16","q8"):raise ValueError("explicit external table quant required")
    if context not in (32768,131072,262144,524288,1048576):raise ValueError("unsupported context profile")
    def gb(x):return int(Decimal(str(x))*10**9)
    def comp(name,size,pool):return {"name":name,"bytes":size,"placement_bytes":None if size is None else {pool:size}}
    weights=gb(art["gpu_weights_gb"])
    ngram=gb(art["external_ngram_"+table+"_gb"])
    cache=context*profiles["kv"]["main_kv_bytes_per_token"][kv]
    return {"model_id":"M02","quant":quant,"kv":kv,"external_table_quant":table,"context_tokens":context,
            "pools_bytes":{"gpu0":gpu_gib*GIB,"host":ram_gib*GIB},
            "components":[comp("weights",weights,"gpu0"),comp("kv",cache,"gpu0"),comp("external_table",ngram,"host")]+
                         [comp(n,None,None) for n in ("draft","architecture_state","runtime_buffers","reserve")],
            "source_ids":sorted(set(model["source_ids"]+profiles["kv"]["source_ids"])),
            "assumption":"All reported GPU weights and main KV on GPU0, full external table on host; no automatic offload. Q8 table quality unverified. Cross-artifact KV applicability conditional."}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenario",type=Path)
    p.add_argument("--quant",default="IQ2_S")
    p.add_argument("--context",type=int,default=262144)
    p.add_argument("--kv",default="int8")
    p.add_argument("--gpu-gib",type=int,default=12)
    p.add_argument("--ram-gib",type=int,default=64)
    p.add_argument("--table",choices=["bf16","q8"],default="q8")
    a=p.parse_args()
    s=json.loads(a.scenario.read_text(encoding="utf-8")) if a.scenario else registry_scenario(a.quant,a.context,a.kv,a.gpu_gib,a.ram_gib,a.table)
    print(json.dumps({"scenario":s,"result":evaluate(s)},indent=2))
