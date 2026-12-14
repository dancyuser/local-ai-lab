"""Offline adapters for operator-generated Strata and Basalt reports.
No execution of third-party programs, no automatic public corpus promotion.
"""
import argparse
import json
import math
import re
from pathlib import Path
from model_requirements import digest

def num(x):
    return x if type(x) in (int,float) and math.isfinite(x) and x>=0 else None

def rate(n,ms):
    n,ms=num(n),num(ms)
    return n*1000/ms if n is not None and ms is not None and ms>0 else None

def strata(data):
    if not isinstance(data,list):raise ValueError("expected Strata benchmark.py results list")
    rows=[]
    seen=set()
    for r in data:
        if r.get("label")=="warmup":continue
        h=r.get("request_sha256")
        if not isinstance(h,str) or not re.fullmatch("[0-9a-f]{64}",h) or h in seen:raise ValueError("missing or duplicate request hash")
        seen.add(h)
        e=r["engine"]
        actual=e.get("prompt_tokens")
        cache=e.get("reused")
        generated=e.get("engine_generated")
        valid=type(actual) is int and type(cache) is int and 0<=cache<=actual
        rows.append({"request_sha256":h,"actual_prompt_tokens_reported":num(actual),
                     "expected_prompt_tokens":num(r.get("expected_prompt_tokens")),
                     "expected_matches":type(actual) is int and actual==r.get("expected_prompt_tokens"),
                     "cached_tokens":num(cache),"completion_tokens_engine":num(generated),
                     "native_prefill_tps":rate(actual-cache,e.get("prompt_ms")) if valid else None,
                     "native_decode_tps":rate(generated,e.get("decode_ms")),
                     "client_ttft_s":num(r.get("client_ttft_s")),"client_total_s":num(r.get("client_elapsed_s")),
                     "finish_reason":r.get("finish_reason") if r.get("finish_reason") in ("stop","length","error") else None,
                     "engine_request_binding":"author_report_not_verified","quality":None})
    return {"protocol":"strata_community_serial_report","rows":rows,"ranking_eligible":False}

def basalt(data):
    if data.get("preset")!="community-1":raise ValueError("unsupported Basalt preset")
    # Only named numeric fields; no notes, submitter, paths or engine args copied.
    keys=("decode_tps","decode_conv_tps","decode_struct_tps","decode_prose_tps","prefill_16k_tps","prefill_64k_tps",
          "accept_conv_pct","accept_struct_pct","accept_prose_pct","draft_len_conv","draft_len_struct","draft_len_prose")
    metrics={k:num(data.get(k)) for k in keys}
    for k in ("accept_conv_pct","accept_struct_pct","accept_prose_pct"):
        if metrics[k] is not None and metrics[k]>100:raise ValueError("acceptance out of range")
    return {"protocol":"basalt_community_1","metrics":metrics,
            "configured_context_tokens":num(data.get("configured_context_tokens")),
            "actual_prompt_tokens":None,"wall_w":None,
            "decode_aggregate_kind":"token_weighted_native_not_concurrency",
            "quality":None,"ranking_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backend",choices=["strata","basalt"],required=True)
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    data=json.loads(a.report.read_text(encoding="utf-8"))
    result=(strata if a.backend=="strata" else basalt)(data)
    result["source_file_sha256"]=digest(a.report)["sha256"]
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
