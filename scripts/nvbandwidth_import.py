"""Offline native nvbandwidth JSON adapter. No benchmark execution or private host strings."""
import argparse,json,math,re
from pathlib import Path
from model_requirements import digest
PIN="96b7eede230ed274be8ece738234d464c2a79d4b"
def safe_name(x):
    if not isinstance(x,str) or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,128}",x):raise ValueError("invalid native name/version")
    return x
def cell(x):
    if x=="N/A":return None
    if isinstance(x,str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?",x):v=float(x)
    elif type(x) in (int,float):v=x
    else:raise ValueError("invalid matrix cell")
    if not math.isfinite(v) or v<=0:raise ValueError("nonpositive/invalid matrix cell")
    return v
def import_report(doc):
    n=doc["nvbandwidth"];cases=n["testcases"]
    if not isinstance(cases,list):raise ValueError("testcases")
    rows=[]
    for c in cases:
        name=safe_name(c["name"]);status=c["status"]
        if status not in ("Passed","Waived","Error","Not Found","Running"):raise ValueError("unknown status")
        raw=c.get("bandwidth_matrix")
        matrix=None;scope=None
        if status=="Passed" and raw is not None and not c.get("error") and not n.get("error"):
            if not isinstance(raw,list) or not raw or any(not isinstance(r,list) or not r or len(r)!=len(raw[0]) for r in raw):raise ValueError("invalid matrix shape")
            matrix=[[cell(x) for x in r] for r in raw]
            if "latency" in name:scope="native_latency_unit_unverified"
            elif "memcpy" in name:scope="native_copy_bandwidth_gbs"
            else:scope="native_metric_unit_unverified"
        rows.append({"name":name,"status":status,"reported_error":bool(c.get("error")),"matrix":matrix,"scope":scope,
                     "physical_gpu_mapping_verified":False,"direct_p2p_link_verified":False,"aggregate_link_bandwidth_gbs":None})
    return {"upstream_contract_commit":PIN,"version":safe_name(n["version"]),"git_version":safe_name(n["git_version"]),
            "device_count_reported":len(n.get("GPU Device list",[])),"suite_error":bool(n.get("error")),"suite_warning":bool(n.get("warning")),
            "testcases":rows,"measurement_hardware_verified":False,"training_eligible":False,
            "scope":"Native matrices only; no sum across directions or pairs, no host/device strings, no assumed NVLink path or measured AC."}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    r=import_report(json.loads(a.report.read_text(encoding="utf-8")));r["source_sha256"]=digest(a.report)["sha256"]
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as o:json.dump(r,o,indent=2,allow_nan=False)
