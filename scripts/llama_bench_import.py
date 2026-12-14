"""Offline llama-bench JSON/JSONL import, separate pp/tg/pg and depth.
No benchmark invocation. No filenames, hostnames or raw logs copied.
"""
import argparse
import json
import math
from pathlib import Path
from model_requirements import digest

def scalar(value):
    # Reject compound metadata, never copy arbitrary nested input or local paths.
    if type(value) in (int,float):return value if math.isfinite(value) else None
    if isinstance(value,str) and len(value)<=64 and all(c.isalnum() or c in '._+- ' for c in value):return value
    if type(value) is bool:return value
    return None

def import_rows(data):
    if not isinstance(data,list):raise ValueError("expected list of rows")
    out=[]
    for x in data:
        pp,tg,depth=(x.get(k) for k in ("n_prompt","n_gen","n_depth"))
        if any(type(v) is not int or v<0 for v in (pp,tg)) or not pp+tg:raise ValueError("invalid pp/tg")
        if depth is not None and (type(depth) is not int or depth<0):raise ValueError("invalid depth")
        avg=x.get("avg_ts");sd=x.get("stddev_ts")
        if type(avg) not in (int,float) or not math.isfinite(avg) or avg<=0:raise ValueError("invalid avg_ts")
        if sd is not None and (type(sd) not in (int,float) or not math.isfinite(sd) or sd<0):raise ValueError("invalid stddev_ts")
        mode="pp" if not tg else "tg" if not pp else "pg"
        out.append({"protocol":"llama_bench_microbenchmark","mode":mode,"prompt_tokens_requested":pp,"generation_tokens_requested":tg,
                    "depth_tokens_requested":depth,"avg_ts":avg,"stddev_ts":sd,"unit":"tok/s",
                    "native_prefill_tps":avg if mode=="pp" else None,"native_decode_tps":avg if mode=="tg" else None,
                    "combined_tps":avg if mode=="pg" else None,"model_size_bytes":scalar(x.get("model_size")),
                    "model_n_params_reported":scalar(x.get("model_n_params")),"build_commit":scalar(x.get("build_commit")),
                    "kv_k":scalar(x.get("type_k")),"kv_v":scalar(x.get("type_v")),"n_gpu_layers":scalar(x.get("n_gpu_layers")),
                    "n_batch":scalar(x.get("n_batch")),"n_ubatch":scalar(x.get("n_ubatch")),"n_threads":scalar(x.get("n_threads")),
                    "split_mode":scalar(x.get("split_mode")),"flash_attn":scalar(x.get("flash_attn")),"quality":None,
                    "actual_prompt_tokens":None,"physical_host_id":None,"training_eligible":False})
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();raw=a.report.read_text(encoding="utf-8")
    try:data=json.loads(raw)
    except json.JSONDecodeError:data=[json.loads(l) for l in raw.splitlines() if l.strip()]
    if isinstance(data,dict):data=[data]
    result={"source_sha256":digest(a.report)["sha256"],"rows":import_rows(data),"ranking_eligible":False}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
