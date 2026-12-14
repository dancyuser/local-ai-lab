"""Manual two-GPU benchmark campaign and offline evidence reconciliation.
No hardware mutation, automatic server start, external execution or publication.
"""
import argparse,csv,json,math
from pathlib import Path
from statistics import median
from controlled_experiments import stable
from model_requirements import digest,no_duplicates
from meter_energy import annotate_waves
ROOT=Path(__file__).resolve().parents[1]
TARGETS=(32768,131072,262144,524288)
# Planning matrix separates platform comparisons, GPU layout, and power sweeps.
# A common task suite is synthetic; this does not prove audit production quality.
def template():
    variants=[
        ("X99-3060x2","MR9D",["H10","H10"],"nominal"),
        ("SP3-3060x2","SP3",["H10","H10"],"nominal"),
        ("X99-3060-3090","MR9D",["H10","H01"],"assumed_caps"),
        ("SP3-3060-3090","SP3",["H10","H01"],"assumed_caps"),
        ("X99-3090x2-250","MR9D",["H01","H01"],"assumed_caps"),
        ("X99-3090x2-225","MR9D",["H01","H01"],"assumed_225w_3090"),
        ("X99-A5000x2","MR9D",["H18","H18"],"nominal"),
        ("X99-4060TIx2","MR9D",["H28","H28"],"nominal"),
        ("X99-V100x2","MR9D",["H121","H121"],"assumed_caps")]
    return {"schema":1,"kind":"unbound_template","variants":[{"id":i,"platform":p,"gpu_hardware_ids":g,"power_profile":w,"ram_gib_target":128,"exact_host_id":None,"runtime_build":None,"artifact_manifest_sha256":None,"config_sha256":None} for i,p,g,w in variants],
            "contexts_tokens":list(TARGETS),"repeats":3,"concurrency":1,"output_cap":128,"task":"lab_v3_exact_token_retrieval","state":"not_executable_missing_local_bindings",
            "physical_gate":"operator verifies circuit, sustained cooling, actual cap/slot map and memory before any run; high-power rows conditional","actual_benchmarks":0}
def hash_ok(h):return isinstance(h,str) and len(h)==64 and all(c in "0123456789abcdef" for c in h)
def bind(spec):
    if spec.get("schema")!=1 or spec.get("kind")!="bound_input":raise ValueError("explicit bound_input required")
    variants=spec["variants"];contexts=spec["contexts_tokens"];rep=spec["repeats"]
    if not 1<=len(variants)<=12 or not contexts or len(set(contexts))!=len(contexts) or any(n not in TARGETS for n in contexts) or type(rep) is not int or not 3<=rep<=5:raise ValueError("campaign limits")
    required=("id","exact_host_id","platform","gpu_hardware_ids","power_profile","ram_gib_target","runtime_build","artifact_manifest_sha256","config_sha256")
    seen=set();cases=[]
    for v in variants:
        if any(k not in v or v[k] is None or v[k]=="" for k in required):raise ValueError("unbound variant")
        if v["id"] in seen or len(v["gpu_hardware_ids"])!=2 or v["ram_gib_target"] not in (128,256):raise ValueError("variant identity or capacity")
        if not all(hash_ok(v[k]) for k in ("artifact_manifest_sha256","config_sha256")):raise ValueError("artifact/config hashes")
        seen.add(v["id"])
        for n in sorted(contexts):
            # One local harness report per variant/context, with fresh and repeated waves.
            cases.append({"case_id":stable([v["id"],n])[:20],"variant":v,"target":n,"window_min":n+128,"repeats":rep,"concurrency":1,"output_cap":128})
    body={"schema":1,"kind":"manual_campaign","cases":cases,"execution":"manual_only","task":"lab_v3_exact_token_retrieval","verified_hardware":False}
    return {**body,"campaign_sha256":stable(body)}
def checked_plan(plan):
    body=dict(plan);h=body.pop("campaign_sha256")
    if stable(body)!=h or body.get("kind")!="manual_campaign":raise ValueError("campaign hash or kind")
    if len({c["case_id"] for c in plan["cases"]})!=len(plan["cases"]):raise ValueError("duplicate case")
def positive(v):return type(v) in (int,float) and math.isfinite(v) and v>0
def reconcile(case,report,samples,max_gap,meter_id):
    v=case["variant"];n=case["target"]
    if report.get("schema")!=3 or report.get("kind")!="exact_token_id_synthetic_retrieval" or report.get("backend")!="llama.cpp":raise ValueError("native v3 report required")
    if report.get("artifact_manifest",{}).get("manifest_sha256")!=v["artifact_manifest_sha256"] or report.get("config_sha256")!=v["config_sha256"] or report.get("engine_declared")!=v["runtime_build"]:raise ValueError("declared artifact/runtime/config mismatch")
    if report.get("window_tokens_declared",0)<case["window_min"]:raise ValueError("allocated window")
    waves=report["waves"];expected=[(i,m) for i in range(case["repeats"]) for m in ("fresh","repeat")]
    if [(w["repeat"],w["cache_mode_requested"]) for w in waves]!=expected:raise ValueError("missing/duplicate/out-of-order waves")
    energy=annotate_waves(report,samples,max_gap,meter_id) if samples is not None else None
    records=[];hashes={};previous=None
    for i,w in enumerate(waves):
        mode=w["cache_mode_requested"];start,end=w["request_start_unix_s"],w["request_end_unix_s"]
        if not positive(start) or not positive(end) or end<=start or previous is not None and start<previous:raise ValueError("wave timestamps")
        previous=end
        if w["concurrency_requested"]!=1 or len(w["rows"])!=1:raise ValueError("C1 expected")
        row=w["rows"][0];h=row.get("token_ids_sha256")
        if not hash_ok(h) or row.get("target_prompt_tokens")!=n:raise ValueError("token workload identity")
        if mode=="fresh":hashes[w["repeat"]]=h
        elif hashes[w["repeat"]]!=h:raise ValueError("repeat prompt changed")
        gates=[]
        if row.get("status")!="complete" or row.get("success") is not True or row.get("normal_finish") is not True:gates.append("failed_or_incomplete")
        if row.get("actual_prompt_tokens_reported")!=n or row.get("context_count_matches_no_truncation") is not True:gates.append("actual_context_unverified")
        if row.get("recall")!=1 or row.get("precision")!=1 or row.get("invented_or_wrong")!=0:gates.append("retrieval_quality_failed")
        if mode=="fresh" and row.get("native_fresh_prompt_tokens")!=n:gates.append("full_prefill_count_unverified")
        for key in ("native_prefill_tps","native_decode_tps","ttft_s","total_s"):
            if not positive(row.get(key)):gates.append("missing_"+key)
        ac=energy["rows"][i]["ac_energy"] if energy else None
        if ac is None:gates.append("wall_energy_missing")
        elif ac["max_interpolated_ac_w"]>1000:gates.append("observed_meter_interpolation_above_project_ceiling")
        records.append({"repeat":w["repeat"],"mode":mode,"prompt_sha256":h,"gates":gates,"status":"screen_pass" if not gates else "screen_incomplete",
                        "metrics":{k:row.get(k) for k in ("native_prefill_tps","native_decode_tps","ttft_s","total_s","completion_tokens","native_fresh_prompt_tokens","actual_prompt_tokens_reported")},
                        "energy":ac})
    fresh=[r for r in records if r["mode"]=="fresh"]
    passed=all(not r["gates"] for r in fresh)
    return {"case_id":case["case_id"],"fresh_records":fresh,"repeat_records":[r for r in records if r["mode"]=="repeat"],
            "fresh_screen_pass":passed,"fresh_medians":{k:median(r["metrics"][k] for r in fresh) for k in ("native_prefill_tps","native_decode_tps","ttft_s","total_s")} if passed else None,
            "fresh_median_wall_joules":median(r["energy"]["estimated_ac_joules_from_meter"] for r in fresh) if passed else None,
            "runtime_artifact_binding_verified":False,"physical_host_verified":False,"effective_context_verified":None,"training_eligible":False}
def comparison(plan,results):
    checked_plan(plan);byid={c["case_id"]:c for c in plan["cases"]};seen={};out=[]
    for result in results:
        k=result["case_id"]
        if k in seen or k not in byid:raise ValueError("duplicate/unknown case result")
        seen[k]=result
    ids=sorted(seen)
    for i,a in enumerate(ids):
        for b in ids[i+1:]:
            ca,cb=byid[a],byid[b];ra,rb=seen[a],seen[b];va,vb=ca["variant"],cb["variant"]
            if ca["target"]!=cb["target"] or va["artifact_manifest_sha256"]!=vb["artifact_manifest_sha256"] or va["runtime_build"]!=vb["runtime_build"] or va["ram_gib_target"]!=vb["ram_gib_target"]:continue
            if not ra["fresh_screen_pass"] or not rb["fresh_screen_pass"]:continue
            if [x["prompt_sha256"] for x in ra["fresh_records"]]!=[x["prompt_sha256"] for x in rb["fresh_records"]]:continue
            out.append({"a":a,"b":b,"target":ca["target"],"a_variant":va["id"],"b_variant":vb["id"],
                        "b_over_a":{k:rb["fresh_medians"][k]/ra["fresh_medians"][k] for k in ra["fresh_medians"]},
                        "energy_b_over_a":rb["fresh_median_wall_joules"]/ra["fresh_median_wall_joules"] if positive(ra["fresh_median_wall_joules"]) else None,
                        "scope":"Matched declared artifact/runtime/target/RAM and prompt hashes; config/host may differ; descriptive ratios of medians, not causal paired blocks.",
                        "causal_verified":False,"training_eligible":False})
    return {"case_count":len(seen),"missing_case_count":len(byid)-len(seen),"comparisons":out,"verified_boms":0}
def read(p):return json.loads(p.read_text(encoding="utf-8"),object_pairs_hook=no_duplicates)
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("x",encoding="utf-8") as f:json.dump(x,f,indent=2,ensure_ascii=False,allow_nan=False)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("template");a.add_argument("--out",type=Path,required=True)
    a=sub.add_parser("bind");a.add_argument("--input",type=Path,required=True);a.add_argument("--out",type=Path,required=True)
    a=sub.add_parser("reconcile");a.add_argument("--plan",type=Path,required=True);a.add_argument("--case-id",required=True);a.add_argument("--report",type=Path,required=True);a.add_argument("--meter-csv",type=Path);a.add_argument("--meter-id",default="local-meter");a.add_argument("--max-gap",type=float,default=3);a.add_argument("--out",type=Path,required=True)
    a=sub.add_parser("compare");a.add_argument("--plan",type=Path,required=True);a.add_argument("--results",type=Path,nargs="+",required=True);a.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if a.cmd=="template":r=template()
    elif a.cmd=="bind":r=bind(read(a.input))
    elif a.cmd=="reconcile":
        plan=read(a.plan);checked_plan(plan);case=next(c for c in plan["cases"] if c["case_id"]==a.case_id)
        samples=None
        if a.meter_csv:
            with a.meter_csv.open(encoding="utf-8",newline="") as f:samples=[(float(x["unix_s"]),float(x["wall_w"])) for x in csv.DictReader(f)]
        before=digest(a.report);r=reconcile(case,read(a.report),samples,a.max_gap,a.meter_id)
        if digest(a.report)!=before:raise ValueError("report changed")
        r["report_sha256"]=before["sha256"];r["campaign_sha256"]=plan["campaign_sha256"]
    else:
        plan=read(a.plan);rs=[read(x) for x in a.results]
        if any(x.get("campaign_sha256")!=plan["campaign_sha256"] for x in rs):raise ValueError("wrong campaign")
        r=comparison(plan,rs)
    write(a.out,r);print(json.dumps({"command":a.cmd,"cases":len(r.get("cases",[])),"variants":len(r.get("variants",[])),"fresh_screen_pass":r.get("fresh_screen_pass"),"comparisons":len(r.get("comparisons",[])),"physical_runs":0 if a.cmd in ("template","bind") else None}))
