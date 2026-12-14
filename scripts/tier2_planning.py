"""Primary Tier2 report: all reachable two-GPU targets, no mandatory Tier3.
Reuse graph, lifecycle and memory engines, separately indexed descriptive evidence.
"""
import argparse,json,sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from bom_optimizer import read,INPUT,pareto,enumerate_boms
from upgrade_graph import build
from lifecycle_optimizer import optimize,CATEGORIES
from memory_feasibility import registry_scenario,evaluate
from runtime_matrix import load,query
from tier2_evidence import from_db
from tier2_extensions import gpu_candidates,offer_review
ROOT=Path(__file__).resolve().parents[1]
def annotate(path,gpus,matrix,evidence):
    n=path["target"];ds=[gpus[g] for g in n["gpu_offers"]]
    pair="+".join(sorted(d["hardware_id"] for d in ds))
    pools=n["vram_pools_gib"];memory={}
    # Test primary GPU placements independently. Never sum two pools into one.
    for ctx in (262144,524288):
        memory[str(ctx)]=[evaluate(registry_scenario("IQ2_S",ctx,"int8",v,n["ram_gib"],"q8"))["status"] for v in pools]
    features=[]
    for d in ds:
        m=query(matrix,"E03","DFlash2","M02",d["backend"],d["arch"])
        features.append({"gpu_offer":d["id"],"states":[x["state"] for x in m["matches"]],"runtime_compatible":None})
    c=n["compatibility"];ev=evidence.get(pair,{})
    return {**path,"pair_hardware_ids":pair,"primary_gpu_only_memory_screens":memory,"memory_scope":"M02 IQ2_S main weights and int8 main KV on each tested GPU separately; full Q8 table on host. Helper/offload unmodeled. Overflow not proof hybrid fails.",
            "strata_dflash_per_device_evidence":features,"mixed_role_compatibility_verified":None,
            "reported_pair_runs":ev.get("runs",0),"reported_pair_fresh_32ki_plus_arms":len(ev.get("paired_fresh_32ki_plus_arms",[])),
            "reported_pair_fresh_256ki_plus_arms":ev.get("paired_fresh_256ki_plus_arms",0),"verified_performance":None,
            "id":str((n["platform"],n["gpu_offers"],n["ram_gib"],n["dimm_count"],n["storage_layout"])),
            "net_high_rub":path["net_capital_range_rub"][1],"scenario_ac_upper_w":c["scenario_ac_w"][1],
            "aggregate_vram_gib":sum(pools),"largest_pool_gib":max(pools),"ram_gib":n["ram_gib"]}
def run(db_path,budget=100000,monthly=30000,delay=1,base_id="MR9D-3060-PALIT-NV3",extended=False):
    tiers=read("builds/tiers.json");policy=next(t for t in tiers if t["id"]=="2")
    if policy["gpu_count"]!=[2,2] or policy["project_role"]!="primary":raise ValueError("Tier2 policy")
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:ev=from_db(db)
    data=read(INPUT);gpus=gpu_candidates(data,extended);matrix=load()
    rates={k:7000 for k in CATEGORIES};scenarios=[]
    objectives={"net_high_rub":"min","scenario_ac_upper_w":"min","aggregate_vram_gib":"max","largest_pool_gib":"max","ram_gib":"max"}
    for profile in (("nominal","assumed_caps","assumed_225w_3090") if extended else ("nominal","assumed_caps")):
        for ceiling in (policy["wall_w_preferred"],policy["wall_w_target"]):
            g=build(base_id,budget,max_gpus=2,power_profile=profile,screen_upper=ceiling,include_h12=True,tier2_only=True,extended=extended)
            l=optimize(base_id,rates,budget,ceiling,g,monthly,delay,include_target_paths=True)
            candidates=[annotate(p,gpus,matrix,ev["pairs"]) for p in l["tier2_target_paths"]]
            if any(len(p["target"]["gpu_offers"])!=2 for p in candidates):raise ValueError("not Tier2")
            # Compare like capacity/AC axes only; not a performance frontier.
            frontier=pareto(candidates,objectives)
            by_pair=defaultdict(list)
            for p in candidates:by_pair[(p["target"]["platform"],p["pair_hardware_ids"],p["ram_gib"],p["target"]["storage_tb"])].append(p)
            cheapest=[min(v,key=lambda x:(x["net_high_rub"],x["scenario_ac_upper_w"],x["id"])) for k,v in sorted(by_pair.items())]
            scenarios.append({"profile":profile,"modeled_upper_ac_w":ceiling,"graph_summary":g["summary"],"candidates":candidates,"frontier_ids":frontier,"frontier_objectives":objectives,"cheapest_per_platform_pair_ram":cheapest,
                              "tier3_required":False,"purchase_ready":False})
    return {"policy":policy,"extended":extended,"professional_offer_review":offer_review() if extended else [],"base_id":base_id,"initial_cash_rub":budget,"monthly_savings_rub":monthly,"sale_delay_months":delay,
            "net_recovery_bps_assumed":rates,"evidence":ev,"scenarios":scenarios,"strict_training_rows":0,
            "scope":"Historical known-part cost and hypothetical resale/power. No ranking by speed, actual AC, runtime compatibility, full TCO or joint cash timing. 2 GPUs only."}
def compact(report):
    picks=[("H10+H10",128),("H10+H01",128),("H121+H121",128),("H28+H28",128),("H02+H02",128),("H01+H01",128),("H18+H18",128),("H10+H18",128),("H29+H29",128),("H30+H30",128),("H19+H19",128)]
    picks=[("+".join(sorted(k.split("+"))),ram) for k,ram in picks]
    out=[]
    for s in report["scenarios"]:
        rows=s["cheapest_per_platform_pair_ram"]
        out.append({"profile":s["profile"],"ceiling":s["modeled_upper_ac_w"],"states":s["graph_summary"]["reachable_nodes"],"target_paths":len(s["candidates"]),"frontier":len(s["frontier_ids"]),
                    "selected_pairs":[{"platform":p["target"]["platform"],"pair":p["pair_hardware_ids"],"ram":p["ram_gib"],"net_high":p["net_high_rub"],"ac_upper":p["scenario_ac_upper_w"],"months":p["cash_flow"]["months_to_target"]} for p in rows if (p["pair_hardware_ids"],p["ram_gib"]) in picks and p["target"]["storage_tb"]==2]})
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,default=ROOT/"out/community.sqlite");p.add_argument("--out",type=Path,default=ROOT/"out/tier2-planning.json");p.add_argument("--budget",type=int,default=100000);p.add_argument("--monthly",type=int,default=30000);p.add_argument("--delay",type=int,default=1);p.add_argument("--base-id",default="MR9D-3060-PALIT-NV3")
    p.add_argument("--extended",action="store_true");a=p.parse_args();r=run(a.db,a.budget,a.monthly,a.delay,a.base_id,a.extended)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    e=r["evidence"];print(json.dumps({"dual_gpu_runs":e["dual_gpu_runs"],"dual_gpu_metric_rows":e["dual_gpu_metric_rows"],"matched_metric_rows":e["matched_metric_rows"],"pairs":{k:{"runs":v["runs"],"fresh_32ki_arms":len(v["paired_fresh_32ki_plus_arms"]),"fresh_256ki_arms":v["paired_fresh_256ki_plus_arms"]} for k,v in e["pairs"].items()}},ensure_ascii=False))
    for s in compact(r):print(json.dumps(s,ensure_ascii=False))
