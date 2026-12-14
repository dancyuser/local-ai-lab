#!/usr/bin/env python3
"""Community evidence pipeline. Python 3.10+, standard library; never executes upstream code."""
import argparse, concurrent.futures, csv, hashlib, json, math, re, sqlite3, sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import quote
from collections import Counter
from contextlib import closing
from statistics import median
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "benchmarks/community"
CATALOG = BASE / "sources.json"
LIMIT = 32 * 1024 * 1024

def dump(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def digest(obj):
    return hashlib.sha256(dump(obj).encode()).hexdigest()

def number(v):
    if isinstance(v, bool):
        return None
    try:
        v = float(v)
        return v if math.isfinite(v) and v >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None

def pick(obj, fields):
    return {k: obj[k] for k in fields.split() if k in obj and obj[k] is not None}

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

def sources():
    return {s["id"]: s for s in read_json(CATALOG)}

def fetch(url):
    # Only called with explicit catalog endpoints or fixed GitHub hosts.
    with urlopen(Request(url, headers={"User-Agent": "local-ai-lab-community/1"}), timeout=45) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("response too large")
    return raw

def snapshot(dest, label, rows):
    dest.mkdir(parents=True, exist_ok=True)
    body = "".join(dump(r) + "\n" for r in rows)
    path = dest / (label + "-" + hashlib.sha256(body.encode()).hexdigest()[:16] + ".jsonl")
    if path.exists():
        if path.read_text(encoding="utf-8") != body: raise ValueError("snapshot collision")
    else:
        with path.open("x", encoding="utf-8") as f:
            f.write(body)
    return path

def sanitize_basal(data):
    obj = pick(data, "date commit engine_version preset model ram_gib cpu ram_gbps os quant kv prefill_16k_tps prefill_64k_tps decode_tps decode_conv_tps decode_struct_tps decode_prose_tps accept_conv_pct accept_struct_pct accept_prose_pct draft_len_conv draft_len_struct draft_len_prose")
    obj["gpus"] = [pick(g, "name vram_gib power_w pcie h2d_gbps") for g in data["gpus"]]
    match = re.search(r"(?:^|\s)--max-context\s+(\d+)(?:\s|$)", data.get("engine_args", ""))
    if match:
        obj["configured_context_tokens"] = int(match.group(1))
    return obj

def summary_fields(x):
    result = {}
    for k in "decode_tps prompt_tps ttft_s prompt_tokens reused_tokens generated_tokens target_tokens cache_hit_pct".split():
        v = x.get(k)
        if isinstance(v, dict):
            result[k] = {a: v[a] for a in ("median","min","max","n") if number(v.get(a)) is not None}
        elif number(v) is not None:
            result[k] = v
    return result

def sanitize_custom_strata(data):
    """Recognize request-level numeric layouts without guessing missing hardware or protocol.
    All output stays in staging, excluded from the performance/price views.
    """
    samples=[]
    def sample(family, index, r, **vals):
        v={k:number(x) for k,x in vals.items() if number(x) is not None}
        if not any(k in v for k in ("decode_tps","prefill_tps","ttft_s","total_s")):
            return
        finish=r.get("finish_reason",r.get("finish"))
        if finish in ("stop","length","error","cancelled","abort","timeout"):
            v["finish_status"]=finish
        v["schema_family"]=family;v["sample_index"]=str(index)
        samples.append(v)
    def engine_request(index,r):
        if r.get("label")=="warmup" or r.get("measured") is False:return
        e=r.get("engine");u=r.get("usage")
        if not isinstance(e,dict) or not isinstance(u,dict):return
        cache=u.get("prompt_tokens_details") or {}
        read=number(e.get("prompt_read"))
        if read is None and number(e.get("prompt_tokens")) is not None and number(e.get("reused")) is not None:
            read=number(e["prompt_tokens"])-number(e["reused"])
        ms=number(e.get("prompt_ms"))
        sample("engine_usage",index,r,actual_tokens=u.get("prompt_tokens"),target_tokens=r.get("expected_prompt_tokens"),read_tokens=read,output_tokens=u.get("completion_tokens"),cached_tokens=cache.get("cached_tokens") if isinstance(cache,dict) else None,decode_tps=e.get("decode_tok_s"),prefill_tps=1000*read/ms if read is not None and read>=0 and ms else None,ttft_s=r.get("client_ttft_s"),total_s=r.get("client_elapsed_s"))
    def native_request(index,r):
        if r.get("measured") is not True or r.get("valid") is False:return
        sample("native_measured",index,r,actual_tokens=r.get("input_tokens"),output_tokens=r.get("output_tokens"),decode_tps=r.get("decode_tps"),prefill_tps=r.get("prompt_tps"),ttft_s=r.get("ttft_s"),total_s=r.get("total_s"))
    if isinstance(data,list):
        for i,r in enumerate(data):
            if not isinstance(r,dict):continue
            if isinstance(r.get("engine"),dict) and isinstance(r.get("usage"),dict):engine_request(i,r)
            elif isinstance(r.get("native"),dict) and "measured" in r:native_request(i,r)
            elif isinstance(r.get("requests"),list):
                for j,q in enumerate(r["requests"]):
                    if isinstance(q,dict):
                        sample("arm_requests",f"{i}/{j}",q,decode_tps=q.get("decode_tps"),prefill_tps=q.get("prefill_tps"),output_tokens=q.get("gen_tokens"),total_s=q.get("wall_s"))
    elif isinstance(data,dict):
        runs=data.get("runs")
        if isinstance(data.get("meta"),dict) and isinstance(runs,list):
            for i,r in enumerate(runs):
                if isinstance(r,dict) and r.get("mode")=="nonstream":
                    sample("meta_nonstream",i,r,actual_tokens=r.get("prompt_tokens_reported"),target_tokens=r.get("target_prompt_tokens"),output_tokens=r.get("completion_tokens_reported"),cached_tokens=r.get("cache_n"),decode_tps=r.get("decode_tok_s"),prefill_tps=r.get("prompt_tok_s"),total_s=r.get("wall_seconds"))
        elif isinstance(data.get("summary"),dict) and isinstance(runs,dict):
            for target,rs in runs.items():
                if not isinstance(rs,list):continue
                for i,r in enumerate(rs):
                    if isinstance(r,dict):
                        sample("summary_runs",f"{target}/{i}",r,actual_tokens=r.get("usage_prompt"),target_tokens=target,output_tokens=r.get("usage_completion"),decode_tps=r.get("gen_tps"),prefill_tps=r.get("prompt_tps"),ttft_s=r.get("ttft_s"),total_s=r.get("total_s"))
        elif isinstance(data.get("hardware"),dict) and isinstance(data.get("engine"),dict) and isinstance(runs,list):
            for i,r in enumerate(runs):
                if isinstance(r,dict) and "config" in r:
                    sample("config_sweep",i,r,actual_tokens=r.get("prompt_tokens"),decode_tps=r.get("decode_tok_s"),prefill_tps=r.get("prefill_tok_s"))
    # Explicit second-pass families; keep metrics in staging, never auto-promote.
    if not samples and isinstance(data,list):
        for i,r in enumerate(data):
            if not isinstance(r,dict):continue
            if {"config","task","prompt_tokens_read","decode_tok_s","prompt_tok_s"} <= r.keys():
                n=number(r.get("prompt_tokens_read"));cache=number(r.get("prompt_tokens_reused"))
                sample("p40_config",i,r,actual_tokens=n+cache if n is not None and cache is not None else None,read_tokens=n,cached_tokens=cache,output_tokens=r.get("generated_tokens"),decode_tps=r.get("decode_tok_s"),prefill_tps=r.get("prompt_tok_s"),ttft_s=r.get("ttft_s_client"),total_s=r.get("total_s_client"))
            elif isinstance(r.get("native"),dict) and r.get("valid") is True and "input_tokens" in r:
                sample("native_valid",i,r,actual_tokens=r.get("input_tokens"),output_tokens=r.get("output_tokens"),decode_tps=r.get("decode_tps"),prefill_tps=r.get("prompt_tps"),ttft_s=r.get("ttft_s"),total_s=r.get("total_s"))
            elif r.get("counted") is True and isinstance(r.get("timings"),dict) and isinstance(r.get("usage"),dict):
                t=r["timings"];u=r["usage"]
                sample("counted_timings",i,r,actual_tokens=u.get("prompt_tokens"),cached_tokens=t.get("cache_n"),output_tokens=u.get("completion_tokens"),decode_tps=t.get("predicted_per_second"),prefill_tps=t.get("prompt_per_second"),ttft_s=r.get("ttft_s"),total_s=r.get("wall_s"))
    elif not samples and isinstance(data,dict):
        for i,r in enumerate(data.get("decode_first_requests_before_calibration") or []):
            if isinstance(r,dict):
                sample("precalibration",i,r,actual_tokens=r.get("prompt_tokens"),cached_tokens=r.get("reused"),output_tokens=r.get("generated"),decode_tps=r.get("decode_tok_s"),prefill_tps=r.get("prompt_tok_s"))
        for i,r in enumerate(data.get("cases") or []):
            if isinstance(r,dict) and "tool_calls_returned" in r:
                sample("functional_latency",i,r,total_s=r.get("wall_s"))
        for i,r in enumerate(data.get("runs") or []):
            if not isinstance(r,dict):continue
            if {"session","group","decode_tok_s","prefill_tok_s"} <= r.keys():
                sample("session_ab",i,r,actual_tokens=r.get("prompt_tokens"),cached_tokens=r.get("reused_tokens"),output_tokens=r.get("output_tokens"),decode_tps=r.get("decode_tok_s"),prefill_tps=r.get("prefill_tok_s"),ttft_s=r.get("ttft_s"),total_s=r.get("elapsed_s"))
            elif r.get("phase")=="measured" and isinstance(r.get("timing"),dict):
                t=r["timing"];ms=number(t.get("prompt_ms"));n=number(t.get("prompt_read"))
                sample("prefill_roofline",i,r,actual_tokens=t.get("prompt_tokens"),read_tokens=n,cached_tokens=t.get("reused"),output_tokens=t.get("generated"),prefill_tps=1000*n/ms if ms and n is not None else None,total_s=r.get("wall_s"))
            elif r.get("complete") is True and "native_prompt_tokens" in r:
                sample("rope_recall",i,r,actual_tokens=r.get("native_prompt_tokens"),cached_tokens=r.get("native_reused_tokens"),output_tokens=r.get("output_tokens"),decode_tps=r.get("decode_tps"),prefill_tps=r.get("prefill_tps"),ttft_s=r.get("ttft_s"),total_s=r.get("total_request_s"))
        for k in ("model/summary.json","combined-final/summary.json"):
            v=data.get(k) or {}
            for i,r in enumerate(v.get("results") or []):
                if isinstance(r,dict) and r.get("passed") is True:
                    sample("component_model_ab",k+":"+str(i),r,actual_tokens=r.get("prompt_tokens"),output_tokens=r.get("actual_outputs"),decode_tps=r.get("TG"),prefill_tps=r.get("PP"),total_s=r.get("request_wall_s"))
        for k in ("main_ab","control_ab"):
            for i,r in enumerate(data.get(k) or []):
                if isinstance(r,dict) and "arm" in r:
                    sample("split_ab",k+":"+str(i)+":decode",r,decode_tps=r.get("decode"))
                    for n in ("3500","9000","29000"):
                        if "pf_"+n in r:sample("split_ab",k+":"+str(i)+":pf_"+n,r,prefill_tps=r["pf_"+n])
        for i,r in enumerate(data.get("records") or []):
            if isinstance(r,dict) and r.get("http")==200 and not r.get("error") and "predicted_tps" in r:
                # TTFT unit is ambiguous in source summary; do not import it.
                sample("http_record",i,r,actual_tokens=r.get("prompt_tokens"),target_tokens=r.get("target_tokens"),cached_tokens=r.get("reused_tokens"),output_tokens=r.get("completion_tokens"),decode_tps=r.get("predicted_tps"),prefill_tps=r.get("prompt_tps"),total_s=r.get("wall_s"))
    return {"format":"strata-custom-evidence-v1","samples":samples} if samples else None

def sanitize_strata(data):
    if isinstance(data, dict) and isinstance(data.get("machine"), dict) and isinstance(data.get("results"), dict):
        m = data["machine"]
        machine = pick(m, "gpu gpu_vram_mib gpu_driver cpu cpu_cores cpu_threads ram_gib os storage strata_version strata_commit engine_version model quant context parallel_slots")
        machine["gpu_detail"] = [pick(g, "pcie power_limit_w") for g in (m.get("gpu_detail") or []) if isinstance(g,dict)]
        machine["engine_info"] = pick(m.get("engine_info") or {}, "kv drafting expert_slots experts kv_resident expert_cache_mib spec mtp_max prefill_cap")
        results = {}
        for k, v in data["results"].items():
            if not isinstance(v, dict):
                continue
            if k == "prompts":
                results[k] = {n: summary_fields(z) for n, z in v.items() if isinstance(z, dict)}
            else:
                results[k] = summary_fields(v)
                if k=="agent":
                    results[k].update(summary_fields({"decode_tps":v.get("turn_decode_tps"),"ttft_s":v.get("turn_ttft_s"),"prompt_tokens":v.get("last_turn_prompt_tokens"),"cache_hit_pct":v.get("hit_pct")}))
                # Keep failure status, not private prompt/output/error text.
                requests = v.get("requests") or []
                results[k]["failed_requests"] = sum(1 for r in requests if isinstance(r, dict) and r.get("ok") is False)
        return {"schema": data.get("schema"), "tool": data.get("tool"), "date": data.get("date"),
                "params": pick(data.get("params") or {}, "runs think"), "machine": machine, "results": results}
    if isinstance(data, dict) and data.get("format") == "strata-standard-benchmark":
        h, s, m, c = (data.get(k) or {} for k in ("hardware","software","model","configuration"))
        out = {"format": data["format"], "schema_version": data.get("schema_version"), "protocol": pick(data.get("protocol") or {}, "id git_commit profile corpus_sha256"),
               "run": pick(data.get("run") or {}, "id started_at status"), "hardware": pick(h, "cpu ram_bytes storage"),
               "software": pick(s, "os strata_commit engine_version build_kind"), "model": pick(m, "id revision source_revision quantization tokenizer_revision"),
               "configuration": pick(c, "context_tokens server_capacity kv_cache"), "requests": []}
        out["hardware"]["gpus"] = [pick(g, "name memory_bytes memory_kind power_limit_w") for g in (h.get("gpus") or []) if isinstance(g,dict)]
        for r in (data.get("requests") or []):
            q = pick(r, "id phase case_id repetition status finish_reason concurrency")
            for k, fields in (("tokens","input_tokens cached_tokens read_tokens output_tokens decode_tokens"),("timings","ttft_s total_s prompt_s decode_s first_answer_s"),("metrics","prompt_tps decode_tps")):
                q[k] = pick(r.get(k) or {}, fields)
            out["requests"].append(q)
        return out
    return sanitize_custom_strata(data)

def github_import(s, dest, latest=False):
    repo, ref = s["repository"], s["ref"]
    if latest:
        head = json.loads(fetch(f"https://api.github.com/repos/{repo}/commits/main"))
        ref = head["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", ref): raise ValueError("invalid upstream commit")
    tree = json.loads(fetch(f"https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"))
    if tree.get("truncated"):
        raise ValueError("incomplete upstream tree")
    files = sorted((x for x in tree["tree"] if x.get("type") == "blob" and x["path"].startswith(s["prefix"]) and x["path"].endswith(s["suffix"])), key=lambda x:x["path"])
    if not files:
        raise ValueError("empty source tree")
    def one(x):
        path = x["path"]
        raw = fetch(f"https://raw.githubusercontent.com/{repo}/{ref}/{quote(path, safe='/')}")
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if blob != x["sha"]:
            raise ValueError("Git blob digest mismatch")
        data = json.loads(raw)
        row = {"source":s["id"],"repository":repo,"revision":ref,"path":path,"blob_sha":blob}
        try:
            clean = sanitize_basal(data) if s["id"] == "basalt" else sanitize_strata(data)
        except (TypeError,ValueError,KeyError,AttributeError,IndexError) as e:
            row["quarantine"]="unsupported field structure: "+type(e).__name__
            return row
        if clean is None:
            row["quarantine"] = "unsupported upstream schema"
        else:
            row["data"] = clean
        return row
    rows, failures = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        for x, fut in zip(files, (list(executor.submit(one, x) for x in files))):
            try:
                rows.append(fut.result())
            except Exception as e:
                failures.append({"path":x["path"],"error_type":type(e).__name__})
    out = snapshot(dest, s["id"]+"-"+ref[:12], rows)
    return {"source":s["id"],"expected":len(files),"downloaded":len(rows),"quarantined":sum("quarantine" in r or (r.get("data") or {}).get("format")=="strata-custom-evidence-v1" for r in rows),"staged_files":sum((r.get("data") or {}).get("format")=="strata-custom-evidence-v1" for r in rows),"failed":failures,"snapshot":str(out)}

def v100_matrix_import(s, dest):
    import io
    repo,ref,path=s["repository"],s["ref"],s["path"]
    raw=fetch(f"https://raw.githubusercontent.com/{repo}/{ref}/{quote(path,safe='/')}")
    blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    if blob!=s["blob_sha"]:
        raise ValueError("matrix blob mismatch")
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    required={"model","quant","vllm_version","torch_cuda","gpu","tp","max_model_len","users","mode","mtp","config","tok_s_per_user","tok_s_aggregate","result_path","notes"}
    if not required <= set(reader.fieldnames or []):raise ValueError("matrix schema")
    rows=[];seen=set();duplicate=0
    for i,x in enumerate(reader,2):
        if x["gpu"]!="V100-32GB" or not x["model"] or not x["result_path"]:
            raise ValueError("unknown matrix hardware or provenance")
        sig=digest(x)
        if sig in seen:
            duplicate+=1;continue
        seen.add(sig)
        tp=number(x["tp"])
        if tp is not None and (tp not in (1,2,4,8)):raise ValueError("unexpected TP")
        users=number(x["users"])
        if not users:raise ValueError("unknown concurrency")
        notes=x.get("notes","")
        quality="suspect" if re.search(r"quality\s*=\s*suspect",notes,re.I) else "failed" if re.search(r"quality\s*=\s*fail|exactness\s*=\s*fail",notes,re.I) else "not_independently_verified"
        d={"format":"reviewed-v1","engine":"vllm","engine_version":x["vllm_version"],
           "model":x["model"],"quant":x["quant"],"context_tokens":number(x["max_model_len"]),
           "gpus":[{"name":"Tesla V100 SXM2 32GB","vram_gib":32} for _ in range(int(tp or 0))],
           "protocol":"v100-matrix; "+x["mode"]+"; users="+x["users"]+"; mtp="+x["mtp"]+"; "+x["config"],
           "evidence_class":"B","status":"reported" if quality=="not_independently_verified" and tp is not None else "quality_or_topology_unqualified",
           "original_url":f"https://github.com/{repo}/blob/{ref}/{path}#L{i}",
           "campaign_id":"v100-matrix:"+x["result_path"],"primary_experiment_id":None,
           "notes":"8-card SXM2/NVLink lab; TP active subset, host CPU/RAM unknown. "+x["torch_cuda"]+"; "+x["config"]+"; "+x["result_path"]+"; "+quality+". Distinct matrix cell, not independent rig. TTFT cache regimes kept separate. "+notes[:500],
           "metrics":[]}
        for col,key,unit in (("tok_s_per_user","per_stream_decode","tok/s"),("tok_s_aggregate","aggregate_decode","tok/s"),("ttft_s","ttft_reported","s"),("ttft_prefix_hit_s","ttft_prefix_hit","s"),("ttft_fa_cold_s","ttft_cold","s"),("memory_gb","reported_memory_gb","GB")):
            val=number(x.get(col))
            if val is not None:d["metrics"].append({"workload":"matrix_users_"+x["users"],"metric":key,"value":val,"unit":unit})
        if not d["metrics"]:continue
        rows.append({"source":s["id"],"repository":repo,"revision":ref,"path":path+"#row-"+str(i),"blob_sha":sig,"data":d})
    out=snapshot(dest,s["id"]+"-"+ref[:12],rows)
    return {"source":s["id"],"expected":reader.line_num-1,"downloaded":len(rows),"exact_duplicate_rows":duplicate,"quarantined":sum(r["data"]["status"]!="reported" for r in rows),"failed":[],"snapshot":str(out),"upstream_blob_sha":blob}

def llmspeed_import(s, dest):
    raw = fetch(s["download"])
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("bulk data is not an array")
    rows = []
    for d in data:
        if not isinstance(d, dict) or not d.get("id"):
            raise ValueError("missing source ID")
        fields = pick(d, "id permalink top_model_name top_backend top_workload accelerator_summary top_decode_tps received_at suite_version")
        rows.append({"source":s["id"],"revision":hashlib.sha256(raw).hexdigest(),"path":str(d["id"]),"blob_sha":digest(fields),"data":fields})
    out = snapshot(dest,s["id"],rows)
    return {"source":s["id"],"expected":len(data),"downloaded":len(rows),"quarantined":0,"failed":[],"snapshot":str(out)}

def rigbase_import(s, dest):
    import io
    raw=fetch(s["download"])
    data=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not {"source","model","tps","gpus"} <= set(data.fieldnames or []):
        raise ValueError("unexpected RigBase CSV schema")
    rows=[]
    revision=hashlib.sha256(raw).hexdigest()
    for d in data:
        fields=pick(d,"build_slug page_url gpus vram_gb cpu ram power model quant engine tps spec_decode prefill_tps prefill_tokens prefill_metric prefill_source ttft_s_measured ttft_prompt_tokens context status source_checked_by_rigbase source power_w_measured power_kind")
        # Preserve original link and row hash; don't treat aggregated data as a second independent test.
        if not str(fields.get("source","")).startswith(("https://","http://")):
            continue
        key=digest(fields)
        rows.append({"source":"rigbase","revision":revision,"path":key,"blob_sha":key,"data":fields})
    if not rows: raise ValueError("no linked RigBase rows")
    out=snapshot(dest,"rigbase",rows)
    return {"source":"rigbase","expected":data.line_num-1,"downloaded":len(rows),"quarantined":0,"failed":[],"snapshot":str(out)}

SCHEMA_VERSION = 1
SCHEMA = """
PRAGMA user_version=1;
PRAGMA foreign_keys=ON;
CREATE TABLE benchmark_sources(id TEXT PRIMARY KEY, url TEXT NOT NULL, status TEXT, license TEXT, metadata TEXT);
CREATE TABLE memory_configs(id TEXT PRIMARY KEY, ram_gib REAL, ram_gbps REAL, channels INTEGER, speed_mts REAL);
CREATE TABLE systems(id TEXT PRIMARY KEY, cpu TEXT, cpu_sockets INTEGER, os TEXT, storage TEXT, memory_id TEXT REFERENCES memory_configs(id), topology_status TEXT, metadata TEXT);
CREATE TABLE gpu_devices(system_id TEXT REFERENCES systems(id), ordinal INTEGER, name TEXT, vram_gib REAL, power_limit_w REAL, pcie TEXT, h2d_gbps REAL, numa INTEGER, PRIMARY KEY(system_id,ordinal));
CREATE TABLE model_artifacts(id TEXT PRIMARY KEY, name TEXT, quant TEXT, revision TEXT, source_scope TEXT);
CREATE TABLE engine_builds(id TEXT PRIMARY KEY, name TEXT, version TEXT, commit_sha TEXT, backend TEXT);
CREATE TABLE benchmark_runs(id TEXT PRIMARY KEY, source_id TEXT REFERENCES benchmark_sources(id), source_path TEXT, blob_sha TEXT, revision TEXT, permalink TEXT, system_id TEXT REFERENCES systems(id), model_id TEXT REFERENCES model_artifacts(id), engine_id TEXT REFERENCES engine_builds(id), measured_at TEXT, protocol TEXT, kv TEXT, context_tokens INTEGER, thinking TEXT, evidence_class TEXT, status TEXT, comparison_scope TEXT, metadata TEXT);
CREATE TABLE benchmark_metrics(run_id TEXT REFERENCES benchmark_runs(id), workload TEXT, metric TEXT, value REAL CHECK(value>=0), unit TEXT, sample_n INTEGER, low REAL, high REAL, target_tokens INTEGER, actual_tokens INTEGER, cache_state TEXT, PRIMARY KEY(run_id,workload,metric));
CREATE TABLE benchmark_failures(run_id TEXT REFERENCES benchmark_runs(id), workload TEXT, status TEXT, count INTEGER);
CREATE TABLE quarantine(source_id TEXT, source_path TEXT, revision TEXT, blob_sha TEXT, reason TEXT);
CREATE TABLE staged_custom_samples(source_id TEXT REFERENCES benchmark_sources(id), source_path TEXT, revision TEXT, blob_sha TEXT, sample_index TEXT, schema_family TEXT, actual_tokens REAL, target_tokens REAL, read_tokens REAL, output_tokens REAL, cached_tokens REAL, decode_tps REAL, prefill_tps REAL, ttft_s REAL, total_s REAL, finish_status TEXT, PRIMARY KEY(source_id,source_path,blob_sha,sample_index));
CREATE TABLE marketplace(id TEXT PRIMARY KEY, price_rub REAL, observed TEXT, budget_eligible INTEGER, decision TEXT, metadata TEXT);
CREATE TABLE market_gpu_links(market_id TEXT REFERENCES marketplace(id), hardware_id TEXT, PRIMARY KEY(market_id,hardware_id));
CREATE TABLE gpu_aliases(name TEXT, vram_gib REAL, hardware_id TEXT, PRIMARY KEY(name,vram_gib));
CREATE TABLE paired_experiments(id TEXT PRIMARY KEY, before_run TEXT REFERENCES benchmark_runs(id), after_run TEXT REFERENCES benchmark_runs(id), before_workload TEXT, after_workload TEXT, metric TEXT, comparison_kind TEXT, variable TEXT, evidence TEXT);
CREATE TABLE legacy_benchmarks(id TEXT PRIMARY KEY, metadata TEXT NOT NULL);
CREATE TABLE discovery_results(id TEXT PRIMARY KEY, source_id TEXT REFERENCES benchmark_sources(id), original_url TEXT, metadata TEXT);
CREATE TABLE system_boms(system_id TEXT REFERENCES systems(id), total_rub REAL CHECK(total_rub>0), verified INTEGER CHECK(verified IN(0,1)), evidence TEXT, PRIMARY KEY(system_id,evidence));
CREATE VIEW paired_deltas AS SELECT p.id,p.comparison_kind,p.variable,p.evidence,p.before_run,p.after_run,p.metric,a.value before_value,b.value after_value,a.unit,100*(b.value-a.value)/NULLIF(a.value,0) change_pct FROM paired_experiments p JOIN benchmark_metrics a ON a.run_id=p.before_run AND a.workload=p.before_workload AND a.metric=p.metric JOIN benchmark_metrics b ON b.run_id=p.after_run AND b.workload=p.after_workload AND b.metric=p.metric AND a.unit=b.unit;
CREATE VIEW measured_metrics AS SELECT r.id run_id,r.source_id,r.permalink,r.protocol,r.evidence_class,r.status,r.comparison_scope,r.context_tokens,r.kv,r.thinking,s.cpu,s.topology_status,mc.ram_gib,mc.ram_gbps,a.name model,a.quant,e.name engine,e.version engine_version,e.commit_sha,m.workload,m.metric,m.value,m.unit,m.sample_n,m.low,m.high,m.target_tokens,m.actual_tokens,m.cache_state FROM benchmark_runs r JOIN systems s ON r.system_id=s.id JOIN memory_configs mc ON s.memory_id=mc.id JOIN model_artifacts a ON r.model_id=a.id JOIN engine_builds e ON r.engine_id=e.id JOIN benchmark_metrics m ON r.id=m.run_id;
CREATE VIEW gpu_price_scenarios AS SELECT r.id run_id, a.hardware_id, p.id market_id,p.price_rub,p.observed,p.budget_eligible,p.decision,m.value decode_tps,1000*m.value/p.price_rub gpu_only_tps_per_1000_rub FROM benchmark_runs r JOIN gpu_devices g ON g.system_id=r.system_id JOIN gpu_aliases a ON a.name=g.name AND a.vram_gib=g.vram_gib JOIN market_gpu_links l ON l.hardware_id=a.hardware_id JOIN marketplace p ON p.id=l.market_id JOIN benchmark_metrics m ON m.run_id=r.id WHERE (SELECT COUNT(*) FROM gpu_devices g2 WHERE g2.system_id=r.system_id)=1 AND (SELECT topology_status FROM systems s WHERE s.id=r.system_id)='reported' AND p.price_rub>0 AND m.metric='decode' AND m.workload IN ('short_chat','community_aggregate') AND r.status='reported' AND r.evidence_class IN ('A','B','C');
"""
ALIASES = [("RTX 3060",12,"H10"),("NVIDIA GeForce RTX 3060",12,"H10"),("RTX 3090",24,"H01"),("NVIDIA GeForce RTX 3090",24,"H01"),("RTX 5060 Ti",16,"H02"),("NVIDIA GeForce RTX 5060 Ti",16,"H02"),("RTX 5070 Ti",16,"H26"),("RTX PRO 4000 Blackwell",24,"H21"),("Intel Arc Pro B60",24,"H141"),("Intel Arc Pro B65",32,"H142"),("Intel Arc Pro B70",32,"H143")]

def insert(db, table, values, ignore=False):
    # Source metadata sometimes uses arrays instead of strings (e.g. storage devices).
    values=tuple(dump(v) if isinstance(v,(dict,list)) else v for v in values)
    db.execute("INSERT "+("OR IGNORE " if ignore else "")+"INTO "+table+" VALUES ("+",".join("?" for _ in values)+")", values)

def metric(db, rid, workload, key, v, unit="tok/s", target=None, actual=None, cache=None):
    n = lo = hi = None
    if isinstance(v, dict):
        n, lo, hi = number(v.get("n")), number(v.get("min")), number(v.get("max"))
        v = v.get("median")
    v = number(v)
    if v is not None:
        insert(db,"benchmark_metrics",(rid,workload,key,v,unit,n,lo,hi,number(target),number(actual),cache))

def val(x):
    return x.get("median") if isinstance(x,dict) else x

def normalize(db, row):
    source, path, blob = row["source"], row["path"], row["blob_sha"]
    rid = digest([source,path,blob])
    if "quarantine" in row:
        insert(db,"quarantine",(source,path,row["revision"],blob,row["quarantine"]))
        return False
    d = row["data"]
    if d.get("format")=="strata-custom-evidence-v1":
        for s in d.get("samples",[]):
            insert(db,"staged_custom_samples",(source,path,row["revision"],blob,s["sample_index"],s["schema_family"],*(s.get(k) for k in ("actual_tokens","target_tokens","read_tokens","output_tokens","cached_tokens","decode_tps","prefill_tps","ttft_s","total_s","finish_status"))))
        insert(db,"quarantine",(source,path,row["revision"],blob,"numeric staging only; hardware and protocol not qualified"))
        return False
    if source=="rigbase" and d.get("format")!="reviewed-v1":
        insert(db,"discovery_results",(rid,source,d.get("source"),dump(d)),True)
        return False
    gpus, cpu, sockets, os, storage, ram, bw, model, quant, artifact_revision, version, commit, protocol, kv, ctx, think = [],None,None,None,None,None,None,None,None,None,None,None,None,None,None,None
    topology, evidence, status = "unknown","C","reported"
    permalink = "https://github.com/"+row["repository"]+"/blob/"+row["revision"]+"/"+path if row.get("repository") else sources()[source]["url"]
    if d.get("format")=="reviewed-v1":
        gpus=d.get("gpus") or [];topology="reported" if gpus else "unknown"
        cpu,sockets,os,storage,ram,bw,model,quant,artifact_revision,version,commit,protocol,kv,ctx,think=(d.get(k) for k in ("cpu","cpu_sockets","os","storage","ram_gib","ram_gbps","model","quant","artifact_revision","engine_version","engine_commit","protocol","kv","context_tokens","thinking"))
        date=d.get("date");status=d.get("status","reported");evidence=d.get("evidence_class","C")
        if evidence not in ("A","B","C","D","E"):raise ValueError("invalid evidence class")
        if isinstance(d.get("original_url"),str) and d["original_url"].startswith("https://"):permalink=d["original_url"]
    elif source == "basalt":
        gpus = d.get("gpus") or []
        topology = "reported" if gpus else "unknown"
        cpu,os,ram,bw = (d.get(k) for k in ("cpu","os","ram_gib","ram_gbps"))
        model,quant,version,commit,protocol,kv,ctx = (d.get(k) for k in ("model","quant","engine_version","commit","preset","kv","configured_context_tokens"))
        date=d.get("date")
        evidence="B" if cpu and version and gpus and quant and kv and protocol else "C"
    elif source == "strata" and "machine" in d:
        m=d["machine"]; info=m.get("engine_info") or {}; verified=d.get("topology_verified_from_report") or {}
        names=m.get("gpu") or []; details=m.get("gpu_detail") or []
        if isinstance(names,str): names=[names]
        gpus=verified.get("gpus") or [{"name":name,"vram_gib":number(m.get("gpu_vram_mib"))/1024 if len(names)==1 and number(m.get("gpu_vram_mib")) is not None else None,**({"pcie":details[i].get("pcie"),"power_w":details[i].get("power_limit_w")} if i<len(details) else {})} for i,name in enumerate(names)]
        topology="reported" if verified.get("gpus") or (len(names)==1 and not re.search(r"(?:2x|3x|4x|dual|triple|even3|split|helper)",path,re.I)) else "partial"
        cpu,os,storage,ram=(m.get(k) for k in ("cpu","os","storage","ram_gib"));sockets=verified.get("cpu_sockets")
        model=verified.get("model") or m.get("model"); quant=verified.get("quant") or m.get("quant")
        version,commit=m.get("engine_version"),m.get("strata_commit")
        kv,ctx,think=info.get("kv"),m.get("context"),str((d.get("params") or {}).get("think"))
        protocol="strata-legacy-"+str(d.get("schema"));date=d.get("date");evidence="B" if cpu and model and gpus and d.get("results") else "C"
    elif source=="strata" and d.get("format")=="strata-standard-benchmark":
        h,s,m,c,p,r=(d.get(k) or {} for k in ("hardware","software","model","configuration","protocol","run"))
        gpus=[{"name":g.get("name"),"vram_gib":number(g.get("memory_bytes"))/2**30 if number(g.get("memory_bytes")) is not None else None,"power_w":g.get("power_limit_w")} for g in h.get("gpus",[])]
        topology="reported" if gpus else "unknown";cpu=h.get("cpu");storage=h.get("storage");ram=number(h.get("ram_bytes"));ram=ram/2**30 if ram is not None else None
        os=dump(s.get("os")) if s.get("os") else None;version=s.get("engine_version");commit=s.get("strata_commit")
        model=m.get("id");quant=m.get("quantization");artifact_revision=m.get("revision");kv=c.get("kv_cache");ctx=c.get("context_tokens")
        protocol=p.get("id");date=r.get("started_at");status=r.get("status") or "unknown";evidence="B" if status=="complete" else "C"
    elif source=="llm-speed":
        model,version,protocol,date=d.get("top_model_name"),None,d.get("suite_version"),d.get("received_at")
        engine=d.get("top_backend");status="summary_only"
        # No parsing of free-form accelerator summaries into hardware specs.
        if isinstance(d.get("permalink"),str) and d["permalink"].startswith("https://llm-speed.com/"):
            permalink=d["permalink"]
    else:
        insert(db,"quarantine",(source,path,row["revision"],blob,"unsupported normalized schema"))
        return False
    memid=digest([ram,bw,None,None]);insert(db,"memory_configs",(memid,number(ram),number(bw),None,None),True)
    # A reported configuration signature is not a physical machine identity.
    # Missing identifiers stay distinct per source path.
    sysid=digest([source,path,cpu,sockets,os,storage,memid,gpus,topology])
    insert(db,"systems",(sysid,cpu,sockets,os,storage,memid,topology,dump({"configuration_signature":digest([cpu,sockets,os,storage,memid,gpus]),"accelerator_summary":d.get("accelerator_summary")})),True)
    for i,g in enumerate(gpus):
        insert(db,"gpu_devices",(sysid,i,g.get("name"),number(g.get("vram_gib")),number(g.get("power_w")),g.get("pcie"),number(g.get("h2d_gbps")),g.get("numa")),True)
    aid=digest([source,model,quant,artifact_revision]);insert(db,"model_artifacts",(aid,model,quant,artifact_revision,source),True)
    ename=d.get("engine") if d.get("format")=="reviewed-v1" else source if source!="llm-speed" else engine
    eid=digest([ename,version,commit]);insert(db,"engine_builds",(eid,ename,version,commit,None),True)
    # No strict cross-engine ranking without artifact hashes, matching workload and exact versions.
    scope="descriptive_only" if not (artifact_revision and version and protocol and status=="complete") else "protocol_candidate"
    if evidence in ("D","E"):
        scope="claim_or_estimate"
    insert(db,"benchmark_runs",(rid,source,path,blob,row["revision"],permalink,sysid,aid,eid,date,protocol,dump(kv) if isinstance(kv,(dict,list)) else kv,number(ctx),think,evidence,status,scope,dump({"provenance":row.get("repository"),"reported_topology":d.get("topology_verified_from_report"),"hardware_verified":False,"notes":d.get("notes"),"legacy_ids":d.get("legacy_ids"),"campaign_id":d.get("campaign_id"),"primary_experiment_id":d.get("primary_experiment_id")})))
    if d.get("format")=="reviewed-v1":
        for m in d.get("metrics",[]):
            metric(db,rid,m["workload"],m["metric"],m["value"],m.get("unit","tok/s"),m.get("target_tokens"),m.get("actual_tokens"),m.get("cache_state"))
        for fail in d.get("failures",[]):
            insert(db,"benchmark_failures",(rid,fail["workload"],fail["status"],fail["count"]))
    elif source=="basalt":
        for k,w in [("prefill_16k_tps","prefill_16k"),("prefill_64k_tps","prefill_64k"),("decode_tps","community_aggregate"),("decode_conv_tps","conversation"),("decode_struct_tps","structured"),("decode_prose_tps","prose")]:
            metric(db,rid,w,"prefill" if k.startswith("prefill") else "decode",d.get(k),target=16384 if "16k" in w else 65536 if "64k" in w else None)
        for w,k in [("conversation","conv"),("structured","struct"),("prose","prose")]:
            metric(db,rid,w,"draft_acceptance",d.get("accept_"+k+"_pct"),"percent")
            metric(db,rid,w,"draft_length",d.get("draft_len_"+k),"tokens")
    elif source=="strata" and "machine" in d:
        res=d["results"]
        cases=[("short_chat",res.get("chat") or {})]+[(f"prompt_{k}",v) for k,v in (res.get("prompts") or {}).items()]+[("agent_"+k,v) for k,v in res.items() if "agent" in k and isinstance(v,dict)]
        for name,v in cases:
            for k,key,unit in [("decode_tps","decode","tok/s"),("prompt_tps","prefill","tok/s"),("ttft_s","ttft","s"),("cache_hit_pct","cache_hit","percent")]:
                metric(db,rid,name,key,v.get(k),unit,target=v.get("target_tokens"),actual=val(v.get("prompt_tokens")),cache="fresh" if val(v.get("reused_tokens"))==0 else None)
            if v.get("failed_requests"):
                insert(db,"benchmark_failures",(rid,name,"failed",v["failed_requests"]))
    elif source=="strata":
        for i,r in enumerate(d.get("requests",[])):
            if r.get("phase")=="warmup":
                continue
            w=str(r.get("case_id") or "request")+"#"+str(i)
            st=r.get("status")
            if st not in ("completed","truncated"):
                insert(db,"benchmark_failures",(rid,w,str(st),1));continue
            # Truncation is recorded explicitly, never counted as task success.
            if st=="truncated":insert(db,"benchmark_failures",(rid,w,"truncated",1))
            for k,key,unit,obj in [("decode_tps","decode","tok/s","metrics"),("prompt_tps","prefill","tok/s","metrics"),("ttft_s","ttft","s","timings"),("total_s","latency","s","timings")]:
                metric(db,rid,w,key,(r.get(obj) or {}).get(k),unit,actual=(r.get("tokens") or {}).get("input_tokens"),cache="fresh" if (r.get("tokens") or {}).get("cached_tokens")==0 else None)
    else:
        metric(db,rid,str(d.get("top_workload") or "unknown"),"decode",d.get("top_decode_tps"))
    return True

def legacy_pdf_rows():
    """Project existing S251 evidence into the relational index without changing the registry.
    One run per original test configuration, not one run per metric.
    """
    data = read_json(ROOT/"benchmarks/registry.json")
    hardware = {x["id"]:x for x in read_json(ROOT/"hardware/registry.json")}
    groups = {}
    for r in data:
        if "S251" not in r.get("source_ids",[]) or r.get("model_id")!="M12":
            continue
        key = {k:v for k,v in r.items() if k not in ("id","metric","value","unit","actual_context_tokens")}
        groups.setdefault(digest(key), []).append(r)
    for rs in groups.values():
        r=rs[0]; h=hardware[r["hardware_id"]]
        ids=[x["id"] for x in rs]
        failed=r.get("hidden_codes_found")==0 and r.get("hidden_codes_total",0)>0
        d={"format":"reviewed-v1","engine":{"E01":"llama.cpp","E03":"strata","E08":"basalt"}[r["engine_id"]],
           "engine_version":r.get("engine_version"),"engine_commit":r.get("engine_build"),
           "model":"Qwen4-35B-A3B","quant":r.get("quant"),"artifact_revision":r.get("artifact_id"),
           "kv":r.get("kv_quant"),"context_tokens":r.get("configured_context_tokens"),"cpu":r.get("cpu"),
           "ram_gib":r.get("ram_gb_reported"),"os":r.get("os"),
           "gpus":[{"name":h["name"],"vram_gib":h.get("vram_gib"),"pcie":r.get("pcie_link_under_load")}],
           "date":None,"protocol":"WW-Qwen4-test-sheet; "+r["scenario"]+"; draft="+str(r.get("drafting")),
           "evidence_class":"B","status":"failed_recall" if failed else "reported",
           "original_url":"https://weightsandwonders.com/static/files/gpu-tier-list-qwen-4-35b-test-sheet.pdf",
           "legacy_ids":ids,"notes":"Source page "+str(r.get("source_page"))+"; reported host RAM units; no measured wall power. Artifact ID is project-local, not a verified upstream revision.",
           "metrics":[{"workload":r["scenario"],"metric":x["metric"],"value":x["value"],"unit":x["unit"],"actual_tokens":x.get("actual_context_tokens")} for x in rs]}
        if failed:
            d["failures"]=[{"workload":r["scenario"],"status":"failed_recall","count":1}]
        yield {"source":"weights-wonders","path":"benchmarks/registry.json#"+",".join(ids),"revision":digest(data),"blob_sha":digest(rs),"data":d}

def build(snapshot_dir, db_path):
    db_path.parent.mkdir(parents=True,exist_ok=True)
    # Stage on the destination filesystem and close SQLite before publishing.
    with TemporaryDirectory(prefix=".community-",dir=db_path.parent) as staging:
        tmp=Path(staging)/"database.sqlite"
        counts=_build_database(snapshot_dir,tmp)
        tmp.replace(db_path)
    return counts

def _build_database(snapshot_dir, path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        catalog=sources()
        for s in catalog.values():insert(db,"benchmark_sources",(s["id"],s["url"],s["status"],s.get("license"),dump(s)))
        seen=set();rows=[]
        for f in sorted(snapshot_dir.glob("*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():rows.append(json.loads(line))
        if 'weights-wonders' in catalog:
            rows.extend(legacy_pdf_rows())
        # Prefer explicitly reviewed topology over automatic metadata for same source blob.
        rows.sort(key=lambda r:(not bool((r.get("data") or {}).get("topology_verified_from_report")), "quarantine" in r, -len(dump(r.get("data") or {}))))
        for r in rows:
            key=(r["source"],r["path"],r["blob_sha"])
            if r["source"] not in catalog:raise ValueError("unregistered source")
            if key in seen:continue
            seen.add(key)
            db.execute("SAVEPOINT one_run")
            try:
                normalize(db,r)
                db.execute("RELEASE one_run")
            except (TypeError,ValueError,KeyError,sqlite3.Error,AttributeError,IndexError) as e:
                db.execute("ROLLBACK TO one_run")
                db.execute("RELEASE one_run")
                insert(db,"quarantine",(r["source"],r["path"],r["revision"],r["blob_sha"],"normalization: "+type(e).__name__))
        hardware_ids={r["id"] for r in read_json(ROOT/"hardware/registry.json")}
        for a in ALIASES:
            if a[2] in hardware_ids:insert(db,"gpu_aliases",a)
        for r in read_json(ROOT/"benchmarks/registry.json"):
            insert(db,"legacy_benchmarks",(r["id"],dump(r)))
        reviewed_market = {"AV-241":"H10","AV-260":"H10","AV-259":"H121","RT-001":"H10","RT-002":"H02","RT-013":"H02"}
        for p in read_json(ROOT/"marketplace/registry.json"):
            insert(db,"marketplace",(p["id"],number(p.get("price_rub")),p.get("observed"),int(p.get("budget_eligible") is True),p.get("decision"),dump(pick(p,"source_type availability price_basis condition"))))
            # Reject bundled listings and missing/ambiguous GPU mappings; manual review still required.
            hs=p.get("hardware_ids") or []
            if len(hs)==1 and reviewed_market.get(p["id"])==hs[0] and p.get("gpu_included") is not False:
                insert(db,"market_gpu_links",(p["id"],hs[0]))
        # Only reviewed pairs are admitted; no causal inference from unmatched rigs.
        for p in read_json(BASE/"paired-experiments.json"):
            ids=[]
            for side in ("before","after"):
                x=p[side]
                found=db.execute("SELECT id FROM benchmark_runs WHERE source_id=? AND source_path=? AND blob_sha=?",(x["source"],x["path"],x["blob_sha"])).fetchone()
                if found is None:break
                ids.append(found[0])
            if len(ids)!=2:continue
            insert(db,"paired_experiments",(p["id"],ids[0],ids[1],p["before"]["workload"],p["after"]["workload"],p["metric"],p["comparison_kind"],p["variable"],p["evidence"]))
        for b in read_json(BASE/"verified-boms.json"):
            # BOM records are explicitly reviewed, not computed from asking prices.
            if not b.get("evidence") or not isinstance(b.get("verified"),bool) or not number(b.get("total_rub")):
                raise ValueError("invalid BOM record")
            insert(db,"system_boms",(b["system_id"],number(b["total_rub"]),int(b["verified"]),b["evidence"]))
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("database integrity error")
        return {t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("benchmark_sources","systems","benchmark_runs","benchmark_metrics","benchmark_failures","quarantine","marketplace","legacy_benchmarks","discovery_results","paired_experiments","staged_custom_samples")}

def report(db_path,out):
    out.mkdir(parents=True,exist_ok=True)
    queries={
      "observations":"SELECT * FROM measured_metrics ORDER BY source_id,model,workload,metric,value DESC",
      "gpu_configurations":"SELECT r.id run_id,r.source_id,r.permalink,s.cpu,s.cpu_sockets,s.topology_status,mc.ram_gib,mc.ram_gbps,g.* FROM benchmark_runs r JOIN systems s ON r.system_id=s.id JOIN memory_configs mc ON s.memory_id=mc.id JOIN gpu_devices g ON s.id=g.system_id",
      "cohorts":"SELECT source_id,protocol,model,quant,engine_version,commit_sha,kv,context_tokens,workload,metric,COUNT(*) n,MIN(value) min_value,MAX(value) max_value FROM measured_metrics WHERE status IN ('reported','complete') AND evidence_class IN ('A','B','C') GROUP BY source_id,protocol,model,quant,engine_version,commit_sha,kv,context_tokens,workload,metric",
      "gpu_price_scenarios":"SELECT * FROM gpu_price_scenarios",
      "paired_deltas":"SELECT * FROM paired_deltas ORDER BY comparison_kind,variable,id",
      "long_context":"SELECT * FROM measured_metrics WHERE actual_tokens>=32768 AND metric IN ('decode','prefill','ttft') AND evidence_class IN ('A','B','C') AND status IN ('reported','complete') ORDER BY actual_tokens DESC",
      "verified_bom_efficiency":"SELECT r.id run_id,m.workload,m.value decode_tps,b.total_rub,1000*m.value/b.total_rub tps_per_1000_rub,b.evidence FROM benchmark_runs r JOIN system_boms b ON r.system_id=b.system_id AND b.verified=1 JOIN benchmark_metrics m ON r.id=m.run_id WHERE m.metric='decode' AND r.evidence_class IN ('A','B') AND r.comparison_scope='protocol_candidate'",
      "energy_efficiency":"SELECT r.id run_id,j.workload,j.value wall_joules,t.value successful_tasks,3600000*t.value/j.value tasks_per_kwh FROM benchmark_runs r JOIN benchmark_metrics j ON r.id=j.run_id AND j.metric='wall_joules' AND j.unit='J' JOIN benchmark_metrics t ON r.id=t.run_id AND t.workload=j.workload AND t.metric='successful_tasks' AND t.unit='count' WHERE j.value>0 AND r.evidence_class IN ('A','B') AND r.status='complete'",
      "task_outcomes":"SELECT * FROM measured_metrics WHERE metric IN ('task_success_rate','successful_tasks','task_completion_time','evidence_recall','citation_accuracy','recovery_success') AND evidence_class IN ('A','B') AND status='complete'",
      "failures":"SELECT * FROM benchmark_failures",
      "quarantine":"SELECT * FROM quarantine",
      "staged_custom_samples":"SELECT * FROM staged_custom_samples",
      "discovery_results":"SELECT * FROM discovery_results",
      "missingness":"SELECT source_id,COUNT(*) metric_rows,SUM(ram_gib IS NULL) missing_ram,SUM(ram_gbps IS NULL) missing_ram_bw,SUM(actual_tokens IS NULL) missing_actual_context,SUM(quant IS NULL) missing_quant FROM measured_metrics GROUP BY source_id"
    }
    with closing(sqlite3.connect(db_path)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("unsupported database schema; rebuild from snapshots")
        for name,sql in queries.items():
            with closing(db.execute(sql)) as rows:
                with (out/(name+".csv")).open("w",encoding="utf-8",newline="") as f:
                    writer=csv.writer(f)
                    writer.writerow([column[0] for column in rows.description])
                    writer.writerows(rows)
        summary={"runs":dict(db.execute("SELECT source_id,COUNT(*) FROM benchmark_runs GROUP BY source_id")),"metrics":db.execute("SELECT COUNT(*) FROM benchmark_metrics").fetchone()[0],"verified_boms":db.execute("SELECT COUNT(*) FROM system_boms WHERE verified=1").fetchone()[0],"verified_market_observations":db.execute("SELECT COUNT(*) FROM marketplace WHERE budget_eligible=1").fetchone()[0],"discovery_rows":db.execute("SELECT COUNT(*) FROM discovery_results").fetchone()[0],"ranking_status":{"gpu_only":"historical scenarios; not full system ROI","full_bom":"blocked until verified BOM","energy":"blocked until measured wall energy and successful tasks","agent_quality":"blocked until comparable task outcomes","upgrade":"blocked until paired verified configurations and costs","long_context":"filter actual_tokens, not allocated context"}}
    (out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--snapshots",type=Path,default=BASE/"snapshots");p.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");p.add_argument("--out",type=Path,default=ROOT/"out/community")
    sub=p.add_subparsers(dest="cmd",required=True)
    refresh=sub.add_parser("refresh");refresh.add_argument("--source",choices=["basalt","strata","llm-speed","rigbase","v100-vllm-matrix","all"],default="all");refresh.add_argument("--latest",action="store_true",help="Resolve a new upstream commit explicitly; old snapshots remain immutable")
    sub.add_parser("build");sub.add_parser("report")
    a=p.parse_args()
    if a.cmd=="refresh":
        results=[]
        for s in sources().values():
            if s["status"] not in ("adapter","matrix_adapter") or a.source not in ("all",s["id"]):continue
            try:results.append(v100_matrix_import(s,a.snapshots) if s["id"]=="v100-vllm-matrix" else github_import(s,a.snapshots,a.latest) if s.get("kind")=="github_tree" else rigbase_import(s,a.snapshots) if s["id"]=="rigbase" else llmspeed_import(s,a.snapshots))
            except Exception as e:results.append({"source":s["id"],"failed":[{"error_type":type(e).__name__}]})
        print(json.dumps(results,indent=2));a.out.mkdir(parents=True,exist_ok=True);(a.out/"refresh-manifest.json").write_text(json.dumps(results,indent=2)+"\n")
        return 2 if any(x["failed"] for x in results) else 0
    if a.cmd=="build":print(json.dumps(build(a.snapshots,a.db),indent=2))
    if a.cmd=="report":print(json.dumps(report(a.db,a.out),indent=2))
    return 0
if __name__=="__main__":sys.exit(main())
