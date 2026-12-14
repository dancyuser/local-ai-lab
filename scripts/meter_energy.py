"""Offline external AC meter integration over explicit, synchronized UTC intervals.
No GPU power estimates, no meter I/O or electrical safety certification.
"""
import argparse
import csv
import json
import math
from pathlib import Path

def integrate(samples,start,end,max_gap):
    if any(not math.isfinite(v) for v in (start,end,max_gap)) or start>=end or max_gap<=0:
        raise ValueError("invalid interval")
    if len(samples)<2 or any(not math.isfinite(t) or not math.isfinite(w) or w<0 for t,w in samples):
        raise ValueError("invalid meter samples")
    if any(t1<=t0 for (t0,_),(t1,_) in zip(samples,samples[1:])):
        raise ValueError("timestamps must strictly increase")
    if start<samples[0][0] or end>samples[-1][0]:
        raise ValueError("interval not fully bracketed")
    joules=0.0
    covered=0.0
    max_seen=0.0
    for (t0,w0),(t1,w1) in zip(samples,samples[1:]):
        lo,hi=max(t0,start),min(t1,end)
        if hi<=lo:continue
        gap=t1-t0
        if gap>max_gap:raise ValueError("meter sample gap exceeds policy")
        p0=w0+(w1-w0)*(lo-t0)/gap
        p1=w0+(w1-w0)*(hi-t0)/gap
        joules+=(p0+p1)*0.5*(hi-lo)
        covered+=hi-lo
        max_seen=max(max_seen,p0,p1)
    if not math.isclose(covered,end-start,rel_tol=1e-9,abs_tol=1e-6):
        raise ValueError("incomplete coverage")
    return {"estimated_ac_joules_from_meter":joules,"average_ac_w":joules/(end-start),
            "max_interpolated_ac_w":max_seen,"duration_s":end-start,"method":"piecewise_linear_trapezoid",
            "clock_sync":"operator_declared","electrical_safety_verified":False}

def annotate(report,samples,max_gap,meter_id):
    rows=[]
    for row in report["rows"]:
        record={"repeat":row.get("repeat"),"cache_mode_requested":row.get("cache_mode_requested"),
                "success":row.get("success"),"ac_energy":None}
        try:
            record["ac_energy"]=integrate(samples,row["request_start_unix_s"],row["request_end_unix_s"],max_gap)
        except (KeyError,TypeError,ValueError) as exc:
            record["error"]=str(exc)
        rows.append(record)
    return {"schema":1,"meter_id_declared":meter_id,"rows":rows,
            "all_intervals_covered":bool(rows) and all(r["ac_energy"] is not None for r in rows),
            "ranking_eligible":False}

def annotate_waves(report,samples,max_gap,meter_id):
    if report.get("schema")!=3 or "waves" not in report:raise ValueError("v3 waves required")
    rows=[]
    previous_end=None
    for wave in report["waves"]:
        start,end=wave["request_start_unix_s"],wave["request_end_unix_s"]
        if previous_end is not None and start<previous_end:raise ValueError("overlapping waves")
        previous_end=end
        successes=sum(r.get("success") is True for r in wave["rows"])
        row={"repeat":wave["repeat"],"cache_mode_requested":wave["cache_mode_requested"],
             "successes":successes,"attempts":len(wave["rows"]),"ac_energy":None,"ac_joules_per_success":None}
        try:
            energy=integrate(samples,start,end,max_gap)
            row["ac_energy"]=energy
            if successes:row["ac_joules_per_success"]=energy["estimated_ac_joules_from_meter"]/successes
        except (TypeError,ValueError) as exc:row["error"]=str(exc)
        rows.append(row)
    return {"schema":2,"meter_id_declared":meter_id,"rows":rows,
            "all_intervals_covered":bool(rows) and all(r["ac_energy"] is not None for r in rows),
            "energy_scope":"wave_including_failed_attempts","ranking_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--waves",action="store_true",help="v3: integrate entire concurrent wave, never individual overlapping requests")
    p.add_argument("--meter-csv",type=Path,required=True,help="unix_s,wall_w; same synchronized clock")
    p.add_argument("--meter-id",required=True,help="non-identifying make/model or local label")
    p.add_argument("--max-gap",type=float,required=True)
    p.add_argument("--out",type=Path,default=Path("out/lab-ac-energy.json"))
    a=p.parse_args()
    report=json.loads(a.report.read_text(encoding="utf-8"))
    with a.meter_csv.open(encoding="utf-8",newline="") as f:
        samples=[(float(r["unix_s"]),float(r["wall_w"])) for r in csv.DictReader(f)]
    result=annotate_waves(report,samples,a.max_gap,a.meter_id) if a.waves else annotate(report,samples,a.max_gap,a.meter_id)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,allow_nan=False)
    raise SystemExit(0 if result["all_intervals_covered"] else 1)
