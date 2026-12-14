"""Conservative evidence reconciliation, source triage and validated local baselines."""
import argparse, csv, hashlib, ipaddress, json, math, re, socket, sqlite3
from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from platform_cohorts import platform_rows, eligible_basalt, COHORT, discovery_queue, write_csv

ROOT=Path(__file__).resolve().parents[1]
ALLOW=set("""llm-speed.com www.reddit.com github.com research.strata2signal.com www.pugetsystems.com jesvs.com habr.com zenn.dev www.intelinside.ai akougkas.io amdai.net gearvn.com stefanosomenzi.com www.vaditaslim.com alexander-ollman.github.io huggingface.co insiderllm.com llm-benchmark.de localaifrontier.com vuln.dev dev.to edagher92-coder.github.io llamabench.ai note.com sams.help inferencekey.com discourse.homelabbrisbane.com.au docker.local-inference-lab.ai joshuawarren.com localllmadvisor.com niklaslenz.com www.gilesthomas.com www.youtube.com""".split())

def canonical(url):
    p=urlsplit(url)
    q=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in ("fbclid","gclid")])
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip("/") or "/",q,p.fragment))

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def probe(url):
    p=urlsplit(url)
    result={"retrieval":"not_attempted","http_status":"","body_sha256":"","bytes":0,"numeric_hint":False}
    if p.scheme!="https" or p.hostname not in ALLOW or p.username or p.password or p.port not in (None,443):
        return {**result,"retrieval":"outside_allowlist"}
    try:
        if not all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)):
            return {**result,"retrieval":"nonpublic_address"}
        with build_opener(NoRedirect()).open(Request(url,headers={"User-Agent":"LocalAILab/1.0 evidence index","Accept":"text/html,application/json,text/plain"}),timeout=7) as response:
            b=response.read(524288)
            return {**result,"retrieval":"retrieved_prefix","http_status":response.status,"body_sha256":hashlib.sha256(b).hexdigest(),"bytes":len(b),"numeric_hint":bool(re.search(rb"(tok(?:ens)?\s*/\s*s|tokens per second|tok/s|llama.bench)",b,re.I))}
    except HTTPError as e:return {**result,"retrieval":"http_error_or_redirect","http_status":e.code}
    except Exception as e:return {**result,"retrieval":type(e).__name__}

def reconcile(db,rows):
    raw=defaultdict(list)
    for r in db.execute("SELECT * FROM staged_custom_samples"):raw[r["source_path"]].append(dict(r))
    reviewed=defaultdict(list)
    for r in rows:
        if r["source_id"]=="strata" and r["source_path"].endswith("/README.md") and r["actual_tokens"]:
            reviewed["/".join(r["source_path"].split("/")[:-1])].append(r)
    out=[]
    for q in db.execute("SELECT * FROM quarantine WHERE source_id='strata' ORDER BY source_path"):
        path=q["source_path"];samples=raw[path];directory="/".join(path.split("/")[:3]);candidates=reviewed[directory]
        matches=[];covered=set()
        for m in candidates:
            col={"decode":"decode_tps","prefill":"prefill_tps","ttft":"ttft_s"}.get(m["metric"])
            if not col:continue
            arm=m["workload"].split("synthetic_")[0].strip("_")
            if arm and arm.lower() not in path.lower():continue
            selected=[s for s in samples if s["actual_tokens"]==m["actual_tokens"] and s[col] is not None and s["finish_status"] not in ("error","abort","timeout","cancelled")]
            if not selected:continue
            value=median(s[col] for s in selected)
            if abs(value-m["value"])<=max(.11,abs(m["value"])*.005):
                matches.append(f'{m["run_id"]}:{m["workload"]}:{m["metric"]}')
                covered.update(s["sample_index"] for s in selected)
        out.append({"path":path,"blob_sha":q["blob_sha"],"samples":len(samples),"reviewed_metrics_matched":len(matches),"samples_with_at_least_one_matching_metric":len(covered),"status":"numeric_overlap_not_independent" if matches else "staged_needs_metadata" if samples else "unsupported","matches":";".join(matches)})
    return out

def forecasts(db,rows):
    signatures={r["id"]:json.loads(r["metadata"]).get("configuration_signature") for r in db.execute("SELECT id,metadata FROM systems")}
    groups=defaultdict(lambda:defaultdict(list))
    for r in rows:
        if eligible_basalt(r) and r["value"]>0 and signatures.get(r["system_id"]):
            groups[tuple(r[k] for k in COHORT)][signatures[r["system_id"]]].append(r["value"])
    output=[]
    for key,g in groups.items():
        vals={k:median(v) for k,v in g.items()}
        if len(vals)<3:continue
        errors=[abs(median([v for h,v in vals.items() if h!=k])-actual)/actual for k,actual in vals.items()]
        output.append({**dict(zip(COHORT,key)),"configuration_groups":len(vals),"estimate":median(vals.values()),"observed_min":min(vals.values()),"observed_max":max(vals.values()),"holdout_median_ape":median(errors),"holdout_max_ape":max(errors),"status":"exploratory_pass" if median(errors)<=.25 and max(errors)<=.5 else "abstain_high_error"})
    return output

def interpolate(points,x):
    for (a,u),(b,v) in zip(points,points[1:]):
        if a<=x<=b:return u+(v-u)*math.log(x/a)/math.log(b/a)
    return None

def context_curves(rows):
    groups=defaultdict(lambda:defaultdict(list))
    for r in rows:
        match=re.fullmatch(r"(.*?)(?:synthetic_)(\d+)",r["workload"])
        if r["source_id"]!="strata" or not match or r["status"]!="reported" or r["metric"] not in ("decode","prefill","ttft") or not r["actual_tokens"] or r["value"]<=0:continue
        groups[(r["run_id"],match[1],r["metric"],r["gpu_names"],r["model"],r["quant"])][r["actual_tokens"]].append(r["value"])
    out=[]
    for key,g in groups.items():
        points=sorted((n,median(v)) for n,v in g.items())
        if len(points)<3:continue
        errors=[abs(interpolate(points[:i]+points[i+1:],n)-v)/v for i,(n,v) in enumerate(points) if 0<i<len(points)-1]
        for target in (4096,16384,32768,65536,131072,262144):
            est=interpolate(points,target)
            if est is None:continue
            out.append(dict(zip(("run_id","arm","metric","gpu","model","quant"),key),target_tokens=target,estimate=est,point_count=len(points),measured_min_tokens=points[0][0],measured_max_tokens=points[-1][0],holdout_median_ape=median(errors),holdout_max_ape=max(errors),status="exploratory_pass" if median(errors)<=.25 and max(errors)<=.5 else "abstain_high_error"))
    return out

def bom_check(db,out):
    data=json.loads((ROOT/"procurement/bom-candidates-2026-12-14.json").read_text())
    market={r["id"]:dict(r) for r in db.execute("SELECT * FROM marketplace")}
    result=[]
    for b in data["candidates"]:
        subtotal=0;missing=[];not_verified=[]
        for item in b["items"]:
            if item.get("market_id"):
                m=market[item["market_id"]]
                if m["price_rub"]!=item["unit_rub"]:raise ValueError("price mismatch "+item["market_id"])
                if not m["budget_eligible"]:not_verified.append(item["component"])
            else:not_verified.append(item["component"])
            if item["unit_rub"] is None:missing.append(item["component"])
            else:subtotal+=item["unit_rub"]*item["quantity"]
        result.append({"id":b["id"],"observed_subtotal_rub":subtotal,"remaining_to_100k_rub":100000-subtotal,"unpriced":";".join(missing),"unverified":";".join(not_verified),"purchase_ready":False})
    write_csv(out/"bom_candidate_checks.csv",result,list(result[0]))
    return result

def run(db_path,out,network=False):
    out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        rows=list(platform_rows(db));recon=reconcile(db,rows)
        write_csv(out/"raw_reconciliation.csv",recon,list(recon[0]) if recon else ["path"])
        urls=defaultdict(set)
        for r in db.execute("SELECT id,source_id,permalink FROM benchmark_runs"):
            if r["permalink"]:urls[canonical(r["permalink"])].add((r["source_id"],r["id"]))
        for r in db.execute("SELECT id,source_id,original_url FROM discovery_results"):
            if r["original_url"]:urls[canonical(r["original_url"])].add((r["source_id"],r["id"]))
        links=[{"canonical_url":u,"source_count":len({x[0] for x in v}),"record_count":len(v),"members":";".join(":".join(x) for x in sorted(v)),"status":"same_link_not_necessarily_same_experiment"} for u,v in urls.items() if len(v)>1]
        write_csv(out/"dedup_url_groups.csv",links,["canonical_url","source_count","record_count","members","status"])
        campaign=defaultdict(list)
        for r in db.execute("SELECT id,source_id,metadata FROM benchmark_runs"):
            m=json.loads(r["metadata"])
            if m.get("campaign_id"):campaign[(r["source_id"],m["campaign_id"])].append(r["id"])
        cg=[{"source":k[0],"campaign":k[1],"members":";".join(v),"records":len(v)} for k,v in campaign.items()]
        write_csv(out/"campaign_groups.csv",cg,["source","campaign","members","records"])
        queue=discovery_queue(db)
        with ThreadPoolExecutor(max_workers=12) as ex:
            results=list(ex.map(probe,[r["original_url"] for r in queue])) if network else [{"retrieval":"not_attempted","http_status":"","body_sha256":"","bytes":0,"numeric_hint":False} for r in queue]
        triage=[]
        for r,p in zip(queue,results):
            linked=urls.get(canonical(r["original_url"]),set())
            primary=sorted(x[0] for x in linked if x[0]!="rigbase")
            triage.append({**r,**p,"linked_normalized_sources":";".join(set(primary)),"qualification":"existing_exact_link" if primary else "manual_protocol_review_required"})
        write_csv(out/"primary_source_triage.csv",triage,list(triage[0]) if triage else ["original_url"])
        f=forecasts(db,rows);c=context_curves(rows)
        write_csv(out/"forecast_basalt.csv",f,COHORT+["configuration_groups","estimate","observed_min","observed_max","holdout_median_ape","holdout_max_ape","status"])
        write_csv(out/"forecast_context.csv",c,list(c[0]) if c else ["run_id"])
        b=bom_check(db,out)
        s={"raw_files":len(recon),"raw_staged_files":sum(bool(r["samples"]) for r in recon),"raw_samples":sum(r["samples"] for r in recon),"raw_overlap_files":sum(r["reviewed_metrics_matched"]>0 for r in recon),"raw_matched_metrics":sum(r["reviewed_metrics_matched"] for r in recon),"priority_links":len(triage),"retrieval":dict(Counter(r["retrieval"] for r in triage)),"exact_primary_links":sum(r["qualification"]=="existing_exact_link" for r in triage),"url_groups":len(links),"cross_source_url_groups":sum(r["source_count"]>1 for r in links),"campaign_groups":len(cg),"basalt_forecast_cohorts":len(f),"basalt_forecast_pass":sum(r["status"]=="exploratory_pass" for r in f),"context_predictions":len(c),"context_pass":sum(r["status"]=="exploratory_pass" for r in c),"purchase_ready_boms":sum(r["purchase_ready"] for r in b)}
        (out/"qualification_summary.json").write_text(json.dumps(s,indent=2)+"\n")
        return s

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");p.add_argument("--out",type=Path,default=ROOT/"out/community");p.add_argument("--probe",action="store_true");a=p.parse_args()
    print(json.dumps(run(a.db,a.out,a.probe),indent=2))
