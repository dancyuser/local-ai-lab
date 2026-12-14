"""Nominal hardware records and separate measured system observations.
No automatic SKU aliasing or measured-bandwidth transfer across systems.
"""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def read(path):return json.loads((ROOT/path).read_text(encoding="utf-8"))
def catalog():
    rows=[]
    for h in read("hardware/registry.json"):
        values={k:h[k] for k in ("vram_gib","vram_gib_options","nominal_gpu_w","tdp_w","memory_bandwidth_gbs","memory_channels","pcie_gen","pcie_lanes","dimm_slots","ram_slots","ram_max_gib") if k in h}
        if values:rows.append({"hardware_id":h["id"],"name":h["name"],"type":h.get("type"),"nominal_or_reported_specifications":values,"source_ids":h.get("source_ids",[]),"status":h["status"],"measured_bandwidth_gbs":None})
    return rows
def ddr_ceiling(channels,mts):
    if channels is None or mts is None:return None
    if type(channels) is not int or type(mts) is not int or channels<=0 or mts<=0:raise ValueError("positive channel count and MT/s")
    return channels*mts*8/1000
def system_observations(dbpath):
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        ram=[dict(x) for x in db.execute("""SELECT s.id AS system_id,r.id AS run_id,r.source_id,r.source_path,r.blob_sha,r.revision,s.cpu,mc.ram_gib,mc.ram_gbps,mc.channels,mc.speed_mts FROM benchmark_runs r JOIN systems s ON r.system_id=s.id JOIN memory_configs mc ON s.memory_id=mc.id WHERE mc.ram_gbps IS NOT NULL ORDER BY r.id""")]
        gpu=[dict(x) for x in db.execute("""SELECT g.system_id,r.id AS run_id,r.source_id,r.source_path,r.blob_sha,r.revision,g.ordinal,g.name,g.vram_gib,g.pcie,g.h2d_gbps FROM gpu_devices g JOIN benchmark_runs r ON r.system_id=g.system_id WHERE g.h2d_gbps IS NOT NULL ORDER BY r.id,g.ordinal""")]
    return {"ram_reported":ram,"h2d_reported":gpu,"scope":"Source-reported system-specific microbenchmark fields; methodology may differ. No transfer to a nominal SKU or new rig."}
def build(db,out):
    out.mkdir(parents=True,exist_ok=True)
    spec=catalog();obs=system_observations(db)
    (out/"nominal.json").write_text(json.dumps(spec,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    (out/"observations.json").write_text(json.dumps(obs,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    return {"nominal_records":len(spec),"ram_reported_rows":len(obs["ram_reported"]),"h2d_reported_rows":len(obs["h2d_reported"]),"new_host_measured_bandwidth":None}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");p.add_argument("--out",type=Path,default=ROOT/"out/hardware-resources")
    a=p.parse_args();print(json.dumps(build(a.db,a.out),indent=2))
