"""Offline adapter for the pinned llmfit recommend --json --codes contract.
No subprocess, install, network or promotion to measured evidence.
"""
import argparse
import json
import math
from pathlib import Path
from model_requirements import digest
PIN="b836ce8c42be4b80cde55a31d4427f7f677ba517"
MODES={"gpu","tensor_parallel","moe_offload","cpu_offload","cpu_only"}
CONF={"measured_local","measured_community","calibrated","estimated","unsupported"}
def num(x):
    if x is None:return None
    if type(x) not in (int,float) or not math.isfinite(x) or x<0:raise ValueError("invalid numeric field")
    return x
def string(x):
    if x is None:return None
    if not isinstance(x,str) or len(x)>256:raise ValueError("invalid text field")
    return x
def import_report(doc,version):
    if not version or not isinstance(version,str) or len(version)>128:raise ValueError("record llmfit --version")
    s=doc["system"]
    if type(s["unified_memory"]) is not bool:raise ValueError("unified_memory must be explicit")
    groups=[]
    for g in s["gpus"]:
        if type(g["count"]) is not int or g["count"]<=0:raise ValueError("GPU group count")
        if type(g["unified_memory"]) is not bool:raise ValueError("GPU pool type")
        groups.append({"name":string(g["name"]),"count":g["count"],"per_card_vram_gib":num(g["vram_gb"]),
                       "group_free_vram_gib":num(g.get("free_vram_gb")),"unified_memory":g["unified_memory"],
                       "backend":string(g["backend"]),"table_bandwidth_gbs":num(g.get("memory_bandwidth_gbps"))})
    rows=[]
    for m in doc["models"]:
        if m["run_mode"] not in MODES or m["estimate_confidence"] not in CONF:raise ValueError("use --codes and compatible llmfit contract")
        b=m["estimate_basis"]
        rows.append({"model":string(m["name"]),"quant":string(m.get("best_quant")),"mode":m["run_mode"],
                     "runtime":string(m["runtime"]),"fit_level_upstream":string(m["fit_level"]),"runnable_upstream":m.get("runnable") is True,
                     "native_context":num(m["context_length"]),"estimated_usable_context":num(m["usable_context"]),
                     "estimate_context":num(m["effective_context_length"]),"disk_weight_estimate_decimal_gb":num(m.get("disk_size_gb")),
                     "required_pool_gib_upstream":num(m["memory_required_gb"]),"available_pool_gib_upstream":num(m["memory_available_gb"]),
                     "moe_offloaded_gib_upstream":num(m.get("moe_offloaded_gb")),"moe_required_pool_excludes_kv":m["run_mode"]=="moe_offload",
                     "decode_tps_upstream_estimate_or_match":num(m.get("estimated_tps")),"confidence_upstream":m["estimate_confidence"],
                     "basis":{"method":string(b["method"]),"gpu_bandwidth_gbs":num(b.get("gpu_bandwidth_gbps")),"ddr_bandwidth_gbs":num(b.get("ddr_bandwidth_gbps")),
                              "efficiency":num(b.get("efficiency")),"assumed_context":num(b.get("assumed_context")),"local_calibration":num(b.get("local_calibration"))},
                     "project_measured_tps":None,"runtime_compatible":None,"purchase_ready":False})
    return {"schema":1,"upstream_contract_commit":PIN,"binary_version_declared":version,"binary_commit_verified":False,
            "system":{"ram_gib":num(s["total_ram_gb"]),"available_ram_gib":num(s["available_ram_gb"]),"unified_memory":s["unified_memory"],
                      "primary_per_card_vram_gib":num(s.get("gpu_vram_gb")),"gpu_groups":groups},"models":rows,
            "scope":"external fit/estimate hints; not physical measurement or verified model placement","training_eligible":False}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,required=True);p.add_argument("--version",required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();result=import_report(json.loads(a.report.read_text(encoding="utf-8")),a.version);result["source_sha256"]=digest(a.report)["sha256"]
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,ensure_ascii=False,allow_nan=False)
