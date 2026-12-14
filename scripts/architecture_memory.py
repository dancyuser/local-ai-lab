"""Architecture-specific screening using reviewed registry facts, not generic hybrid inference."""
import argparse
import json
from decimal import Decimal,ROUND_CEILING
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def moe_payload(total_parameters,active_parameters,average_bits):
    # Hypothetical uniform representation of all weights, excluding metadata.
    if any(type(x) is not int or x<=0 for x in (total_parameters,active_parameters)) or active_parameters>total_parameters:
        raise ValueError("invalid parameter counts")
    bits=Decimal(str(average_bits))
    if not bits.is_finite() or not 0<bits<=32:raise ValueError("invalid bits")
    return {"all_weights_hypothetical_bytes":int((total_parameters*bits/8).to_integral_value(rounding=ROUND_CEILING)),
            "active_parameters":active_parameters,"total_parameters":total_parameters,
            "active_weight_traffic_bytes_per_token":None,"resident_bytes":None,
            "note":"All experts stored; active count does not establish routed bytes, cache hits or residency."}

def qwen_main_kv(context,streams,fmt):
    data=json.loads((ROOT/"context/profiles.json").read_text(encoding="utf-8"))["kv"]
    if type(context) is not int or type(streams) is not int or not 0<context<=1048576 or not 0<streams<=128:
        raise ValueError("invalid context/streams")
    if fmt not in data["main_kv_bytes_per_token"]:raise ValueError("unsupported format")
    per=data["main_kv_bytes_per_token"][fmt]
    return {"model":data["model"],"engine":data["engine"],"format":fmt,"context_per_stream":context,"streams":streams,
            "main_kv_bytes":per*context*streams,"architecture_state_bytes":None,"draft_bytes":None,"runtime_buffers_bytes":None,
            "complete_memory_requirement_bytes":None,"source_ids":data["source_ids"],
            "assumption":"Independent fully allocated sequences; main KV only; no shared prefix, elastic pool or GDN/QSA overhead assumed."}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--context",type=int,default=262144);p.add_argument("--streams",type=int,default=1)
    p.add_argument("--kv",default="int8");p.add_argument("--model-id",default="M02");p.add_argument("--bits",type=str,default="4")
    a=p.parse_args()
    m=next(x for x in json.loads((ROOT/"models/registry.json").read_text(encoding="utf-8")) if x["id"]==a.model_id)
    out=moe_payload(int(Decimal(str(m["total_b"]))*10**9),int(Decimal(str(m["active_b"]))*10**9),a.bits)
    out["main_kv"]=qwen_main_kv(a.context,a.streams,a.kv) if a.model_id=="M02" else None
    out["model_id"]=a.model_id
    print(json.dumps(out,indent=2))
