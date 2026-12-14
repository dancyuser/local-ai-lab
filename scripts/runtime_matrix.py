"""Evidence-scoped lookup. No match is unknown, never unsupported."""
import argparse
import json
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
STATES={"not_offered_in_documented_server","documented_conditional","author_report","candidate"}

def registry(path):return json.loads((ROOT/path).read_text(encoding="utf-8"))

def load():
    data=registry("compatibility/runtime-optimizations.json")
    refs={k:{r["id"] for r in registry(p)} for k,p in
          (("engine_id","engines/registry.json"),("model_id","models/registry.json"),("source_ids","sources/registry.json"))}
    seen=set()
    for row in data["rows"]:
        if row["id"] in seen or row["state"] not in STATES:raise ValueError("invalid matrix row")
        seen.add(row["id"])
        for k in ("engine_id","model_id"):
            if row[k] is not None and row[k] not in refs[k]:raise ValueError("bad registry reference")
        if not row["source_ids"] or not set(row["source_ids"])<=refs["source_ids"]:raise ValueError("bad source")
    return data["rows"]

def arch_match(rule,value):
    if rule is None:return True
    if value is None:return False
    if rule.endswith("+"):
        # Exact NVIDIA compute capability notation only; future generations remain conditional.
        return bool(re.fullmatch(r"sm_\d+",value)) and int(value[3:])>=int(rule[3:-1])
    return rule==value

def query(rows,engine,feature,model=None,backend=None,arch=None,version=None):
    matches=[]
    for row in rows:
        if row["engine_id"]!=engine or row["feature"]!=feature:continue
        if any(row[k] is not None and row[k]!=v for k,v in (("model_id",model),("backend",backend),("version",version))):continue
        if not arch_match(row["arch"],arch):continue
        matches.append(row)
    return {"status":"evidence_found_requires_runtime_verification" if matches else "unknown",
            "matches":matches,"runtime_compatible":None,"ranking_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine",required=True)
    p.add_argument("--feature",required=True)
    p.add_argument("--model")
    p.add_argument("--backend")
    p.add_argument("--arch")
    p.add_argument("--version")
    a=p.parse_args()
    print(json.dumps(query(load(),a.engine,a.feature,a.model,a.backend,a.arch,a.version),indent=2))
