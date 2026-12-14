"""Directed, monotone, historical parts-only upgrade scenarios.
No physical compatibility or prediction certification. Bounded to at most two GPUs.
"""
import argparse
import heapq
import json
from collections import Counter
from pathlib import Path
from bom_optimizer import enumerate_boms,read,INPUT,PLAN
from hardware_compatibility import evaluate,bridge_check
ROOT=Path(__file__).resolve().parents[1]
def build(base_id,budget=100000):
    data=read(INPUT);plan=read(PLAN);compat=read("compatibility/boards-2026-12-14.json")
    hw={r["id"]:r for r in read("hardware/registry.json")};market={r["id"]:r for r in read("marketplace/registry.json")}
    platforms={r["id"]:r for r in data["platforms"]};gpus={r["id"]:r for r in data["gpus"]}
    base=next(r for r in enumerate_boms(budget)["candidates"] if r["id"]==base_id)
    if base["sockets"]!=1:raise ValueError("single socket policy")
    # State: platform, GPU offer multiset, RAM GiB, DIMM count, storage TB, original storage SKU or replacement.
    start=(base["platform_id"],(base["gpu_id"],),base["ram_gib"],platforms[base["platform_id"]]["dimm_count"],1,base["storage_id"])
    def price(offer,qty=1):
        r=market[offer]
        if r["decision"]=="reject" or type(r["price_rub"]) is not int or r["price_rub"]<=0:raise ValueError("invalid historical offer")
        return r["price_rub"]*qty
    def node(s):
        platform,ids,ram,dimms,ssd,storage=s;devices=[gpus[i] for i in ids]
        c=evaluate(platforms[platform],devices,ram,dimms,ssd,compat,hw,data["power_assumption"])
        pools=[hw[g["hardware_id"]]["vram_gib"] for g in devices]
        tier2=len(ids)==2 and 24<=sum(pools)<=96 and 128<=ram<=256 and 2<=ssd<=4
        tier3=48<=sum(pools)<=96 and ram==256 and 8<=ssd<=16
        return {"platform":platform,"gpu_offers":list(ids),"vram_pools_gib":pools,"aggregate_vram_capacity_gib":sum(pools),
                "ram_gib":ram,"dimm_count":dimms,"storage_tb":ssd,"storage_layout":storage,
                "tier2_capacity_target":tier2,"tier3_capacity_target":tier3,"effective_context_verified":None,"compatibility":c}
    def edges(s):
        platform,ids,ram,dimms,ssd,storage=s
        p=platforms[platform]
        def edge(dest,action,low,high,offers,replaced,notes):
            return dest,{"action":action,"known_parts_cost_range_rub":[low,high],"offer_quantities":offers,
                         "replaced_component_groups":replaced,"additional_unpriced_costs":notes,
                         "verified_total_cost_rub":None,"resale_credit_rub":0,"purchase_ready":False}
        # One change per edge. No replacement of a pair; supported search space is intentionally bounded.
        if len(ids)==1:
            old=ids[0];oldcap=hw[gpus[old]["hardware_id"]]["vram_gib"]
            for i,g in gpus.items():
                cap=hw[g["hardware_id"]]["vram_gib"];cost=price(g["offer"])
                extra=plan["allowances"]["v100_duct_cable"] if "v100_duct_cable" in g["allowances"] else [0,0]
                notes=["shipping_installation","thermal_and_psu_changes","stock_and_exact_sku"]
                if i==old:notes=notes+["second_unit_at_same_historical_price_unverified"]
                yield edge((platform,tuple(sorted((old,i))),ram,dimms,ssd,storage),"add_gpu",cost+extra[0],cost+extra[1],{g["offer"]:1},[],notes)
                if cap>oldcap:
                    yield edge((platform,(i,),ram,dimms,ssd,storage),"replace_gpu",cost+extra[0],cost+extra[1],{g["offer"]:1},["gpu"],notes)
        if ram==64:
            # New homogeneous kit replaces uncertain existing DIMMs, no assumption of mixed kit or resale.
            cost=price("AV-217");yield edge((platform,ids,128,4,ssd,storage),"replace_ram_128",cost,cost,{"AV-217":1},["ram"],["delivery_and_qvl_ecc_population"])
        if ram==128:
            # 8 x32 GiB, historical per-module offer, re-populate all four/eight channels as applicable.
            cost=price("AV-310",8);yield edge((platform,ids,256,8,ssd,storage),"replace_ram_256",cost,cost,{"AV-310":8},["ram"],["delivery_and_qvl_ecc_population"])
        if ssd==1:
            cost=price("RT-006");yield edge((platform,ids,ram,dimms,2,storage+"+KC3000"),"add_ssd_1tb",cost,cost,{"RT-006":1},[],["port_adapter_heatsink_and_delivery","boot_and_lane_sharing"])
        if ssd==2:
            cost=price("RT-010",2);yield edge((platform,ids,ram,dimms,8,"2xKC3000-4TB"),"replace_storage_8tb",cost,cost,{"RT-010":2},["storage"],["two_units_stock","ports_adapters_heatsinks_and_migration"])
        if platform!="SP3":
            # A conservative platform migration: no RAM/case/cooler transfer assumed; retain GPU and SSD only.
            target=max(128,ram)
            q=8;rid="AV-211" if target==128 else "AV-310"
            cost=price("AV-286")+price(rid,q)
            ranges=[plan["allowances"][k] for k in ("sp3_cooler","sp3_case")]
            yield edge(("SP3",ids,target,q,ssd,storage),"migrate_sp3",cost+sum(x[0] for x in ranges),cost+sum(x[1] for x in ranges),
                       {"AV-286":1,rid:q},["board_cpu","ram","case","cooler"],["delivery","psu_reuse_and_case_fit","gpu_and_ssd_revalidation"])
    # Dijkstra on nonnegative upper quoted-parts scenario, tie-break fewer replaced groups.
    # Exclude hard blocks from traversal, not from the audit. Unknown gates remain visible.
    best={start:(0,0)};prev={};seen={};all_edges=[];queue=[(0,0,start)]
    while queue:
        cost,replacements,s=heapq.heappop(queue)
        if best[s]!=(cost,replacements):continue
        n=node(s);seen[s]=n
        if n["compatibility"]["hard_blocks"]:continue
        for t,e in edges(s):
            tn=node(t);blocked=tn["compatibility"]["hard_blocks"]
            all_edges.append({"from":list(s),"to":list(t),**e,"hard_blocks":blocked})
            if blocked:continue
            key=(cost+e["known_parts_cost_range_rub"][1],replacements+len(e["replaced_component_groups"]))
            if key<best.get(t,(float("inf"),float("inf"))):
                best[t]=key;prev[t]=(s,e);heapq.heappush(queue,(*key,t))
    def path(s):
        end=s;seq=[]
        while s!=start:
            old,e=prev[s];seq.append({"to":node(s),**e});s=old
        seq.reverse()
        return {"target":node(end),"steps":seq,"incremental_known_parts_range_rub":[sum(e["known_parts_cost_range_rub"][i] for e in seq) for i in (0,1)],
                "initial_planning_range_rub":[base["cost_low_rub"],base["cost_high_rub"]],
                "cumulative_initial_plus_known_parts_range_rub":[base[k]+sum(e["known_parts_cost_range_rub"][i] for e in seq) for i,k in enumerate(("cost_low_rub","cost_high_rub"))],
                "replaced_group_events":best[end][1],"full_lifecycle_cost_rub":None,"purchase_ready":False}
    goals={}
    for tier in (2,3):
        for scope in ("same_platform","allow_migration"):
            options=[s for s,n in seen.items() if n[f"tier{tier}_capacity_target"] and not n["compatibility"]["hard_blocks"] and (scope=="allow_migration" or s[0]==start[0])]
            goals[f"tier{tier}_{scope}"]=path(min(options,key=lambda s:(best[s],s))) if options else None
    return {"base_id":base_id,"base_planning_eligible":base["planning_eligible"],"start":node(start),
            "nodes":list(seen.values()),"edges":all_edges,"goals":goals,
            "summary":{"reachable_nodes":len(seen),"evaluated_edges":len(all_edges),"blocked_edges":sum(bool(e["hard_blocks"]) for e in all_edges),"verified_paths":0},
            "scope":"Bounded two-GPU, historical known-parts high-cost minimization then replacement count. Capacity targets only, not speed, context or verified fit. No resale, no omitted cost assigned zero."}
def main(budget=100000):
    rows=enumerate_boms(budget)
    ids=[r["id"] for r in rows["candidates"] if r["id"] in rows["planning_frontier"]]
    ids.append("SP3-3060-PALIT-NV3")
    return {"graphs":[build(i,budget) for i in ids],"bridge_examples":[bridge_check(read("compatibility/boards-2026-12-14.json"),g,p,n) for g,p,n in [(["A100 PCIe"]*2,40.64,3),(["RTX 3090"]*2,40.64,1),(["Tesla V100 PCIe 16GB"]*2,40.64,1)]],
            "verified_paths":0}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--base-id");p.add_argument("--budget",type=int,default=100000);p.add_argument("--out",type=Path,default=ROOT/"out/upgrade-graph.json")
    a=p.parse_args();r=build(a.base_id,a.budget) if a.base_id else main(a.budget)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    for g in r.get("graphs",[r]):
        print(json.dumps({"base_id":g["base_id"],**g["summary"],"goals":{k:{"cost":v["cumulative_initial_plus_known_parts_range_rub"],"platform":v["target"]["platform"],"pools":v["target"]["vram_pools_gib"],"ram":v["target"]["ram_gib"],"storage":v["target"]["storage_tb"],"ac":v["target"]["compatibility"]["nominal_ac_scenario_w"],"replacements":v["replaced_group_events"]} if v else None for k,v in g["goals"].items()}},indent=2))
