#!/usr/bin/env python3
"""Descriptive platform cohorts from the normalized evidence DB (standard library)."""
import argparse
import csv
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parents[1]

def write_csv(path, rows, fields):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader();w.writerows(rows)

def platform_rows(db):
    db.row_factory=sqlite3.Row
    devices=defaultdict(list)
    for g in db.execute("SELECT * FROM gpu_devices ORDER BY system_id,ordinal"):
        devices[g["system_id"]].append(dict(g))
    query="""SELECT r.id AS run_id,r.source_id,r.source_path,r.permalink,r.protocol,r.context_tokens,
        r.evidence_class,r.status,r.comparison_scope,r.kv,r.metadata AS run_metadata,
        s.id AS system_id,s.cpu,s.cpu_sockets,s.os,s.storage,s.topology_status,
        mc.ram_gib,mc.ram_gbps,a.name AS model,a.quant,a.revision AS artifact_revision,
        e.name AS engine,e.version AS engine_version,e.commit_sha,
        m.workload,m.metric,m.value,m.unit,m.sample_n,m.target_tokens,m.actual_tokens,m.cache_state
        FROM benchmark_runs r JOIN systems s ON r.system_id=s.id
        JOIN memory_configs mc ON s.memory_id=mc.id JOIN model_artifacts a ON r.model_id=a.id
        JOIN engine_builds e ON r.engine_id=e.id JOIN benchmark_metrics m ON r.id=m.run_id"""
    for raw in db.execute(query):
        row=dict(raw);g=devices[row["system_id"]];full=row["topology_status"]=="reported" and bool(g)
        row["gpu_count"]=len(g) if full else None
        row["gpu_names"]=" + ".join(str(x["name"]) for x in g)
        row["pcie"]=" + ".join(x["pcie"] or "unknown" for x in g)
        for key,field in [("vram_gib","vram_gib_reported_total"),("power_limit_w","gpu_power_limit_w_total")]:
            row[field]=sum(x[key] for x in g) if full and all(x[key] is not None for x in g) else None
        row["h2d_gbps"]=g[0]["h2d_gbps"] if full and len(g)==1 else None
        meta=json.loads(row.pop("run_metadata"))
        row["notes"]=meta.get("notes")
        row["legacy_ids"]=",".join(meta.get("legacy_ids") or [])
        yield row

COHORT=["source_id","protocol","model","quant","kv","engine_version","commit_sha","context_tokens","gpu_names","vram_gib_reported_total","workload","metric","unit"]

def eligible_basalt(row):
    return (row["source_id"]=="basalt" and row["status"]=="reported" and row["gpu_count"]==1
            and row["metric"] in ("decode","prefill") and row["unit"]=="tok/s"
            and row["workload"] in ("conversation","structured","prose","community_aggregate","prefill_16k","prefill_64k")
            and all(row.get(k) is not None and row.get(k)!="" for k in COHORT))

def summarize(rows, keys):
    groups=defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    out=[]
    for key,group in groups.items():
        # one metric per source run, not claims of unique physical machines
        values=[x["value"] for x in group]
        out.append({**dict(zip(keys,key)),"report_count":len({x["run_id"] for x in group}),
                    "median":median(values),"minimum":min(values),"maximum":max(values),
                    "comparison":"observational; not causal; model artifact hash may be absent"})
    return sorted(out,key=lambda r:tuple(str(r[k]) for k in keys))

def quarantine_coverage(db):
    # Directory-level coverage, not equivalence of raw reports.
    reviewed=defaultdict(list)
    for r in db.execute("SELECT source_path,permalink FROM benchmark_runs WHERE source_id='strata' AND source_path LIKE '%/README.md'"):
        reviewed["/".join(r["source_path"].split("/")[:3])].append(r["permalink"])
    out=[]
    for q in db.execute("SELECT * FROM quarantine ORDER BY source_id,source_path"):
        r=dict(q);matches=reviewed.get("/".join(r["source_path"].split("/")[:3]),[]) if r["source_id"]=="strata" else []
        r["review_status"]="related_readme_reviewed_raw_unparsed" if matches else "unresolved"
        r["reviewed_reports"]=";".join(matches);out.append(r)
    return out

PATTERNS = {"RTX3060":r"\b3060\b","RTX3080":r"\b3080\b","RTX3090":r"\b3090\b","RTX4060Ti":r"\b4060\s*Ti\b","RTX5060Ti":r"\b5060\s*Ti\b","V100":r"\bV100\b","Pascal Tesla":r"\b(?:P100|P40)\b","MI50/MI210":r"\b(?:MI50|MI210)\b","Intel Arc":r"\b(?:B60|B65|B70|A770|B580)\b","R9700":r"\bR9700\b","Xeon":r"\bXeon\b","EPYC":r"\bEPYC\b","Threadripper":r"\bThreadripper\b"}
def discovery_queue(db):
    # Exact original URL is a discovery key, not proof that the tests are duplicates.
    grouped=defaultdict(list)
    for row in db.execute("SELECT original_url,metadata FROM discovery_results"):
        if row["original_url"]:grouped[row["original_url"]].append(json.loads(row["metadata"]))
    out=[]
    for url,group in grouped.items():
        tags=set()
        for d in group:
            blob=str(d.get("gpus",""))+" "+str(d.get("cpu",""))
            tags.update(k for k,v in PATTERNS.items() if re.search(v,blob,re.I))
        if not tags:continue
        out.append({"original_url":url,"discovery_rows":len(group),"candidate_tags":"; ".join(sorted(tags)),
                    "gpus":"; ".join(sorted({str(d.get("gpus")) for d in group if d.get("gpus")})),
                    "cpus":"; ".join(sorted({str(d.get("cpu")) for d in group if d.get("cpu")})),
                    "models":"; ".join(sorted({str(d.get("model")) for d in group if d.get("model")})),
                    "checked_by_aggregator_rows":sum(str(d.get("source_checked_by_rigbase","")).lower()=="yes" for d in group),
                    "reported_power_rows":sum(bool(d.get("power_w_measured")) for d in group),
                    "primary_status":"not independently reviewed"})
    return sorted(out,key=lambda x:(-len(x["candidate_tags"].split("; ")),-x["discovery_rows"],x["original_url"]))

def run(db_path,out):
    out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows=list(platform_rows(db))
        if not rows:raise ValueError("empty analytical database")
        write_csv(out/"platform_observations.csv",rows,list(rows[0]))
        selected=[r for r in rows if eligible_basalt(r)]
        summaries=summarize(selected,COHORT)
        write_csv(out/"basalt_exact_build_cohorts.csv",summaries,COHORT+["report_count","median","minimum","maximum","comparison"])
        host_keys=COHORT+["cpu","os","gpu_power_limit_w_total","pcie","ram_gib","ram_gbps"]
        # Keep full platform combinations distinct. No inferred causal RAM or PCIe deltas.
        variants=[r for r in selected if all(r.get(k) is not None and r.get(k)!="" and r.get(k)!="unknown" for k in host_keys)]
        write_csv(out/"basalt_platform_variants.csv",summarize(variants,host_keys),host_keys+["report_count","median","minimum","maximum","comparison"])
        covered=quarantine_coverage(db)
        write_csv(out/"quarantine_review_status.csv",covered,["source_id","source_path","revision","blob_sha","reason","review_status","reviewed_reports"])
        long=[r for r in rows if r["actual_tokens"] is not None and r["actual_tokens"]>=32768 and r["metric"] in ("decode","prefill","ttft","prefill_estimate","native_decode") and r["status"] in ("reported","complete") and r["evidence_class"] in ("A","B","C")]
        write_csv(out/"platform_long_context.csv",sorted(long,key=lambda r:(-r["actual_tokens"],r["source_id"],r["workload"],r["metric"])),list(rows[0]))
        queue=discovery_queue(db)
        write_csv(out/"primary_source_queue.csv",queue,["original_url","discovery_rows","candidate_tags","gpus","cpus","models","checked_by_aggregator_rows","reported_power_rows","primary_status"])
        summary={"priority_discovery_links":len(queue),"platform_metric_rows":len(rows),"exact_build_basalt_metrics":len(selected),
                 "exact_build_basalt_cohorts":len(summaries),"complete_platform_metric_rows":len(variants),
                 "long_context_metric_rows":len(long),"quarantine_raw":len(covered),
                 "quarantine_with_related_review":sum(x["review_status"]!="unresolved" for x in covered),
                 "quarantine_without_related_review":sum(x["review_status"]=="unresolved" for x in covered)}
        (out/"platform_summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
        return summary

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");p.add_argument("--out",type=Path,default=ROOT/"out/community");a=p.parse_args()
    print(json.dumps(run(a.db,a.out),indent=2))
