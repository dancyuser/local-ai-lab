"""Planning-only exhaustive curated BOM enumeration and Pareto screening.
No shopping action, no implicit verification or measured performance prediction.
"""
import argparse
import itertools
import json
import math
from pathlib import Path
from collections import Counter
from memory_feasibility import registry_scenario,evaluate
from hardware_resources import ddr_ceiling
from runtime_matrix import load as load_matrix,query as matrix_query
ROOT=Path(__file__).resolve().parents[1]
INPUT="procurement/optimizer-inputs-2026-12-14.json"
PLAN="procurement/bom-planning-2026-12-14.json"
OBJECTIVES={"cost_high_rub":"min","vram_gib":"max","ram_gib":"max","ssd_tbw":"max"}

def read(path):return json.loads((ROOT/path).read_text(encoding="utf-8"))
def positive_int(v):return type(v) is int and v>0
def pareto(rows,objectives=OBJECTIVES):
    if not objectives or any(v not in ("min","max") for v in objectives.values()):raise ValueError("objectives")
    eligible=[x for x in rows if all(type(x.get(k)) in (int,float) and math.isfinite(x[k]) for k in objectives)]
    def dominates(a,b):
        v=[(a[k]-b[k])*(1 if direction=="min" else -1) for k,direction in objectives.items()]
        return all(x<=0 for x in v) and any(x<0 for x in v)
    return [a["id"] for a in eligible if not any(dominates(b,a) for b in eligible if b["id"]!=a["id"])]
def power(cpu,gpu,sockets,assumptions):
    c=cpu.get("tdp_w");g=gpu.get("nominal_gpu_w")
    if c is None or g is None:return None
    low,high=assumptions["other_dc_w"];eff_low,eff_high=assumptions["efficiency"]
    if not 0<eff_low<=eff_high<=1 or not 0<=low<=high:raise ValueError("power assumptions")
    return [math.floor((c*sockets+g+low)/eff_high),math.ceil((c*sockets+g+high)/eff_low)]
def enumerate_boms(budget=100000,allow_dual=False,context=262144,quant="IQ2_S",kv="int8",table="q8",require_dflash=False):
    if not positive_int(budget):raise ValueError("positive budget")
    data=read(INPUT);plan=read(PLAN);market={x["id"]:x for x in read("marketplace/registry.json")};hw={x["id"]:x for x in read("hardware/registry.json")};matrix=load_matrix()
    rows=[]
    for p,g,s in itertools.product(data["platforms"],data["gpus"],data["storage"]):
        ident=p["id"]+"-"+g["id"]+"-"+s["id"]
        h=hw[g["hardware_id"]];cpu=hw[p["cpu"]];board=hw[p["board"]]
        offers=p["offers"]+[{"id":g["offer"],"qty":1}]+data["common_offers"]+([{"id":s["offer"],"qty":1}] if "offer" in s else [])
        parts=[];total=0;hard=[];unknown=list(data["required_gates"])
        if len({x["id"] for x in offers})!=len(offers):raise ValueError("duplicate offer")
        for x in offers:
            q=x["qty"];m=market[x["id"]];price=m["price_rub"]
            if not positive_int(q) or not positive_int(price):raise ValueError("missing/invalid price "+x["id"])
            if m["decision"]=="reject":hard.append("rejected_offer:"+x["id"])
            total+=q*price
            parts.append({"market_id":x["id"],"quantity":q,"unit_rub":price,"observed":m.get("observed"),"decision":m["decision"],"availability":m.get("availability"),"budget_eligible":m.get("budget_eligible",False)})
        if g["hardware_id"] not in market[g["offer"]]["hardware_ids"]:raise ValueError("GPU offer mapping")
        if "observation" in s:
            o=plan["observations"][s["observation"]];total+=o["rub"];parts.append({"observation":s["observation"],"quantity":1,"unit_rub":o["rub"],"kind":o["kind"]})
        if p["id"]!="SP3":
            o=plan["observations"]["case"];total+=o["rub"];parts.append({"observation":"case","quantity":1,"unit_rub":o["rub"],"kind":o["kind"]})
        allowances=data["common_allowances"]+p["allowances"]+g["allowances"]
        if len(set(allowances))!=len(allowances):raise ValueError("duplicate allowance")
        low=total+sum(plan["allowances"][k][0] for k in allowances);high=total+sum(plan["allowances"][k][1] for k in allowances)
        if low>budget:hard.append("planning_low_exceeds_budget")
        elif high>budget:unknown.append("budget_band_crosses_limit")
        if p["sockets"]!=1 and not allow_dual:hard.append("single_socket_policy")
        if p["ram_gib"]<64:hard.append("ram_below_tier1")
        if h["vram_gib"]<12:hard.append("vram_below_tier1")
        if s["capacity_tb"]<1:hard.append("ssd_below_tier1")
        if s["scope"]=="boot_only_candidate":unknown.append("dedicated_offload_storage_not_included")
        if g["backend"]!="CUDA":unknown.append("alternate_backend_not_qualified")
        upper_channels=board.get("memory_channels",board.get("ram_channels"))
        populated=min(p["dimm_count"],upper_channels) if upper_channels is not None else None
        ddr=ddr_ceiling(populated,p["dimms_mts"])
        ac=power(cpu,h,p["sockets"],data["power_assumption"])
        if ac is None:unknown.append("power_scenario_missing")
        elif ac[0]>1000:hard.append("assumed_ac_scenario_exceeds_ceiling")
        elif ac[1]>850:unknown.append("assumed_ac_scenario_above_normal_target")
        if ac and ac[1]>600:unknown.append("tier1_600w_target_unverified")
        mem=evaluate(registry_scenario(quant,context,kv,h["vram_gib"],p["ram_gib"],table))
        # Failure is specific to GPU-resident weights + main KV. Hybrid remains unknown.
        opt=matrix_query(matrix,"E03","DFlash2","M02",g["backend"],g["arch"])
        if require_dflash and any(x["state"]=="not_offered_in_documented_server" for x in opt["matches"]):hard.append("required_dflash_not_offered_in_cited_strata_server")
        elif require_dflash:unknown.append("required_dflash_local_verification")
        rows.append({"id":ident,"platform_id":p["id"],"gpu_id":g["id"],"gpu_hardware_id":g["hardware_id"],"gpu_offer":g["offer"],
                     "storage_id":s["id"],"sockets":p["sockets"],"ram_gib":p["ram_gib"],"vram_gib":h["vram_gib"],"ssd_tb":s["capacity_tb"],"ssd_tbw":s["tbw"],
                     "gpu_nominal_bandwidth_gbs":h.get("memory_bandwidth_gbs"),"max_populated_channels_assumed":populated,"ddr_payload_ceiling_gbs":ddr,
                     "parts":parts,"allowance_ranges_rub":{k:plan["allowances"][k] for k in allowances},"cost_low_rub":low,"cost_high_rub":high,
                     "cost_basis":"historical_price_plus_hypothetical_allowances","ac_scenario_w":ac,"ac_measured_w":None,
                     "m02_memory":mem,"m02_memory_scope":"all reported weights and main KV on sole GPU, full table host; no offload inference",
                     "strata_dflash_evidence":opt,"hard_blocks":hard,"unknown_gates":unknown,"purchase_ready":False,
                     "planning_eligible":not hard and high<=budget,"decode_tps_prediction":None,"effective_context_verified":None})
    eligible=[r for r in rows if r["planning_eligible"]]
    frontier=pareto(eligible)
    return {"schema":1,"budget_rub":budget,"allow_dual":allow_dual,"context_tokens":context,"quant":quant,"kv":kv,"table":table,"require_dflash":require_dflash,
            "candidates":rows,"planning_frontier":frontier,"frontier_objectives":OBJECTIVES,
            "scope":"Capacity/cost/endurance only, historical scenario frontier; not speed or purchase ranking",
            "summary":{"enumerated":len(rows),"planning_eligible":len(eligible),"frontier":len(frontier),"purchase_ready":0,
                       "hard_blocks":dict(Counter(x for r in rows for x in r["hard_blocks"])),
                       "under_budget_band_crossing":sum(r["cost_low_rub"]<=budget<r["cost_high_rub"] for r in rows),
                       "m02_gpu_placement_over_capacity":sum(r["m02_memory"]["status"]=="known_lower_bound_exceeds_pool" for r in rows)}}
def upgrade_options(report,base_id,resale_rub=0):
    if type(resale_rub) is not int or resale_rub<0:raise ValueError("resale scenario")
    base=next(x for x in report["candidates"] if x["id"]==base_id)
    out=[]
    for r in report["candidates"]:
        if r["platform_id"]!=base["platform_id"] or r["storage_id"]!=base["storage_id"] or r["gpu_id"]==base["gpu_id"]:continue
        # Buy replacement at historical GPU price, no credit for whole old BOM. Resale only explicit hypothetical.
        new=next(x["unit_rub"] for x in r["parts"] if x.get("market_id")==r["gpu_offer"])
        old=next(x["unit_rub"] for x in base["parts"] if x.get("market_id")==base["gpu_offer"])
        if resale_rub>old:raise ValueError("resale scenario exceeds historical original GPU cost")
        extra=r["allowance_ranges_rub"].get("v100_duct_cable",[0,0])
        out.append({"to":r["id"],"action":"replace_gpu","cash_outlay_range_rub":[new+extra[0],new+extra[1]],"hypothetical_resale_rub":resale_rub,
                    "net_increment_range_rub":[new+extra[0]-resale_rub,new+extra[1]-resale_rub],"vram_after_gib":r["vram_gib"],
                    "fit_verified":False,"purchase_ready":False})
        out.append({"to":r["id"],"action":"add_gpu","cash_outlay_range_rub":[new+extra[0],new+extra[1]],"hypothetical_resale_rub":0,
                    "net_increment_range_rub":[new+extra[0],new+extra[1]],"vram_pools_gib":[base["vram_gib"],r["vram_gib"]],
                    "aggregate_vram_is_usable":None,"additional_psu_cooling_case_cost_rub":None,"fit_verified":False,"purchase_ready":False})
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--budget",type=int,default=100000);p.add_argument("--allow-dual",action="store_true")
    p.add_argument("--context",type=int,default=262144);p.add_argument("--quant",default="IQ2_S");p.add_argument("--kv",default="int8");p.add_argument("--table",default="q8")
    p.add_argument("--require-dflash",action="store_true");p.add_argument("--base-id");p.add_argument("--resale-rub",type=int,default=0)
    p.add_argument("--out",type=Path,default=ROOT/"out/bom-optimizer.json")
    a=p.parse_args();result=enumerate_boms(a.budget,a.allow_dual,a.context,a.quant,a.kv,a.table,a.require_dflash)
    if a.base_id:result["upgrade_scenarios"]=upgrade_options(result,a.base_id,a.resale_rub)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({"summary":result["summary"],"frontier":[{k:r[k] for k in ("id","cost_low_rub","cost_high_rub","vram_gib","ram_gib","ssd_tbw","ac_scenario_w")} for r in result["candidates"] if r["id"] in result["planning_frontier"]]},indent=2))
