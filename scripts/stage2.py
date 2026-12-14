"""Stage-2 provenance ledger: source review and exact raw-sample bindings.
Never creates a second benchmark from an aggregate's raw requests.
"""
import argparse, json, sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median
from platform_cohorts import discovery_queue, write_csv
from qualification import canonical, reconcile
from platform_cohorts import platform_rows

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/"benchmarks/community"
COLS={"decode":"decode_tps","prefill":"prefill_tps","ttft":"ttft_s","total_time":"total_s"}
TOL={"decode":.051,"prefill":.51,"ttft":.051,"total_time":.051}
STATES={"numeric_subset","qualitative_subset","blocked"}

def load(name):
    obj=json.loads((BASE/name).read_text(encoding="utf-8"))
    if obj["version"]!=1:raise ValueError("unsupported review version")
    return obj

def primary(db,reviews):
    queue=discovery_queue(db)
    keyed={r["original_url"]:r for r in queue}
    seen=set();byurl={}
    catalog={r[0] for r in db.execute("SELECT id FROM benchmark_sources")}
    for r in reviews:
        u=r["url"]
        if u in seen or u not in keyed or r["state"] not in STATES or not r["evidence"]:
            raise ValueError("invalid primary review: "+u)
        seen.add(u)
        if not set(r["source_ids"])<=catalog:raise ValueError("unknown source id")
        if r["state"]=="numeric_subset":
            if not r["source_ids"] or not all(db.execute("SELECT 1 FROM benchmark_runs WHERE source_id=? LIMIT 1",(s,)).fetchone() for s in r["source_ids"]):raise ValueError("numeric review without run")
        byurl[u]=r
    return [{**row,"review_state":byurl.get(u,{}).get("state","pending"),"review_evidence":byurl.get(u,{}).get("evidence"),"normalized_sources":";".join(byurl.get(u,{}).get("source_ids",[])),"review_note":byurl.get(u,{}).get("note")} for u,row in keyed.items()]

def verify_group(selected,metrics,mode):
    """Strict metric reconciliation against named report arm, not a global closest match."""
    wanted=defaultdict(dict)
    for m in metrics:
        if m["metric"] in COLS and m["actual_tokens"] is not None:
            if m["metric"] in wanted[m["actual_tokens"]]:raise ValueError("ambiguous metric arm")
            wanted[m["actual_tokens"]][m["metric"]]=m["value"]
    if not wanted or set(wanted)!={r["actual_tokens"] for r in selected}:
        raise ValueError("actual context mismatch")
    checked=0
    for n,ms in wanted.items():
        rs=[r for r in selected if r["actual_tokens"]==n]
        if len(rs)!=(3 if mode=="median_by_actual_tokens" else 1):raise ValueError("repetition mismatch")
        if mode=="median_by_actual_tokens" and any(r["cached_tokens"]!=0 or r["output_tokens"]!=256 or r["finish_status"] in ("error","timeout","cancelled","abort") for r in rs):raise ValueError("cache/output/finish mismatch")
        for m,v in ms.items():
            vals=[r[COLS[m]] for r in rs]
            if any(x is None for x in vals) or abs(median(vals)-v)>TOL[m]:
                raise ValueError(f"reported/raw median mismatch: {n} {m} {vals} vs {v}")
            checked+=1
    return checked

def bind_raw(db,bindings):
    seen=set();results=[];summaries={}
    for b in bindings:
        key=(b["source"],b["source_path"],b["blob_sha"])
        if key in seen:raise ValueError("duplicate raw binding")
        seen.add(key)
        raw=[dict(r) for r in db.execute("SELECT * FROM staged_custom_samples WHERE source_id=? AND source_path=? AND blob_sha=?",key)]
        if not raw or any(r["revision"]!=b["revision"] for r in raw):raise ValueError("raw identity missing or wrong revision")
        # A reviewed README must be present in the same revision, not merely a directory match.
        report_runs=[dict(r) for r in db.execute("SELECT * FROM benchmark_runs WHERE source_id=? AND blob_sha=? AND revision=?",(b["source"],b["readme_blob_sha"],b["revision"])) if r["source_path"].split("#")[0]==b["reviewed_readme"]]
        if not report_runs:raise ValueError("reviewed report missing")
        byindex={r["sample_index"]:r for r in raw};covered=set();matched=0;metrics_checked=0
        for g in b["groups"]:
            ix=g["sample_indices"] if g["sample_indices"] is not None else list(byindex)
            if len(ix)!=g["expected_samples"] or len(set(ix))!=len(ix) or not set(ix)<=byindex.keys() or covered.intersection(ix):
                raise ValueError("invalid or overlapping sample indices")
            selected=[byindex[i] for i in ix];covered.update(ix)
            mode=g["mode"];rid=None
            if mode in ("median_by_actual_tokens","single_request"):
                found=[r for r in report_runs if r["source_path"]==g["run_path"]]
                if len(found)!=1:raise ValueError("ambiguous report run")
                rid=found[0]["id"]
                metrics=[dict(r) for r in db.execute("SELECT * FROM benchmark_metrics WHERE run_id=?",(rid,))]
                # A multi-arm report shares one run ID. Bind only the explicitly named workload arm.
                prefix=g.get("workload_prefix")
                if prefix:
                    metrics=[m for m in metrics if m["workload"].startswith(prefix)]
                metrics_checked+=verify_group(selected,metrics,mode);matched+=len(selected)
            elif mode!="metadata_only" or g["run_path"] is not None:
                raise ValueError("invalid binding mode")
            for row in selected:
                i=row["sample_index"];over=g.get("sample_metadata",{}).get(i,{})
                for col in ("actual_tokens","cached_tokens"):
                    if over.get(col) is not None and row[col] is not None and row[col]!=over[col]:raise ValueError("raw metadata conflict")
                results.append({"source_id":key[0],"source_path":key[1],"blob_sha":key[2],"revision":b["revision"],"sample_index":i,"configuration_label":g["label"],"report_path":b["reviewed_readme"],"report_blob_sha":b["readme_blob_sha"],"run_id":rid,"actual_tokens":row["actual_tokens"] if row["actual_tokens"] is not None else over.get("actual_tokens"),"cached_tokens":row["cached_tokens"] if row["cached_tokens"] is not None else over.get("cached_tokens"),"status":"aggregate_member_not_independent" if rid else "metadata_bound_not_promoted","ranking_eligible":False})
        if covered!=set(byindex):raise ValueError("unbound sample in reviewed file")
        summaries[key]={"bound_samples":len(covered),"aggregate_members":matched,"checked_metrics":metrics_checked}
    return results,summaries

def run(db_path,out):
    out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        sources=primary(db,load("primary-reviews-stage2.json")["reviews"])
        samples,bound=bind_raw(db,load("raw-bindings-stage2.json")["bindings"])
        historical={(r["path"],r["blob_sha"]):r for r in reconcile(db,list(platform_rows(db)))}
        raw_files=[]
        for q in db.execute("SELECT * FROM quarantine WHERE source_id='strata' ORDER BY source_path,blob_sha"):
            r=dict(q);key=(r["source_id"],r["source_path"],r["blob_sha"])
            old=historical.get(key[1:],{})
            b=bound.get(key,{})
            n=db.execute("SELECT COUNT(*) FROM staged_custom_samples WHERE source_id=? AND source_path=? AND blob_sha=?",key).fetchone()[0]
            raw_files.append({**r,"samples":n,**{x:b.get(x,0) for x in ("bound_samples","aggregate_members","checked_metrics")},"prior_numeric_overlap_metrics":old.get("reviewed_metrics_matched",0),"qualification":"bound_not_independent" if b else "numeric_overlap_only" if old.get("reviewed_metrics_matched") else "pending_metadata_review","ranking_eligible":False})
        # Candidate identity groups across representations. Do not collapse by URL alone.
        candidates=defaultdict(list)
        for r in db.execute("SELECT id,source_id,source_path,blob_sha,revision,permalink,metadata FROM benchmark_runs"):
            m=json.loads(r["metadata"])
            if m.get("primary_experiment_id"):
                candidates[("explicit_experiment_id",m["primary_experiment_id"])].append((r["source_id"],r["id"]))
            if r["permalink"]:
                candidates[("canonical_url",canonical(r["permalink"]))].append((r["source_id"],r["id"]))
        groups=[{"key_kind":k[0],"key":k[1],"member_count":len(v),"source_count":len({s for s,_ in v}),"members":";".join(f"{s}:{i}" for s,i in sorted(v)),"decision":"manual_identity_review_required"} for k,v in sorted(candidates.items()) if len({s for s,_ in v})>1]
        write_csv(out/"stage2_primary_ledger.csv",sources,list(sources[0]))
        write_csv(out/"stage2_raw_file_ledger.csv",raw_files,list(raw_files[0]))
        write_csv(out/"stage2_sample_bindings.csv",samples,list(samples[0]))
        write_csv(out/"stage2_cross_source_candidates.csv",groups,["key_kind","key","member_count","source_count","members","decision"])
        counts=dict(Counter(r["review_state"] for r in sources))
        result={"priority_links":len(sources),"primary_states":counts,"raw_files":len(raw_files),"raw_samples":sum(r["samples"] for r in raw_files),"bound_files":len(bound),"bound_samples":len(samples),"aggregate_members":sum(b["aggregate_members"] for b in bound.values()),"checked_metrics":sum(b["checked_metrics"] for b in bound.values()),"metadata_only_samples":sum(r["status"]=="metadata_bound_not_promoted" for r in samples),"pending_raw_files":sum(r["qualification"]=="pending_metadata_review" for r in raw_files),"numeric_overlap_only_files":sum(r["qualification"]=="numeric_overlap_only" for r in raw_files),"raw_promoted_to_benchmark_runs":0,"cross_source_candidate_groups":len(groups)}
        (out/"stage2_summary.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
        return result

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite")
    parser.add_argument("--out",type=Path,default=ROOT/"out/community")
    args=parser.parse_args()
    print(json.dumps(run(args.db,args.out),indent=2))
