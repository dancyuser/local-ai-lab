"""Directed, monotone, historical parts-only upgrade scenarios.
No physical compatibility or prediction certification. Default two GPUs, optional four-GPU planning extension.
"""
import argparse
import heapq
import json
from collections import Counter
from pathlib import Path
from bom_optimizer import enumerate_boms,read,INPUT,PLAN
from hardware_compatibility import evaluate,bridge_check
from tier2_extensions import gpu_candidates
ROOT=Path(__file__).resolve().parents[1]
def build(base_id,budget=100000,allow_alternate_backend=False,max_gpus=2,power_profile="nominal",screen_upper=None,include_h12=False,tier2_only=False,extended=False):
    if extended and not tier2_only:raise ValueError("extended offers are Tier2-only")
    if tier2_only and max_gpus!=2:raise ValueError("Tier2 primary graph requires exactly two GPU maximum")
    h12_enabled=include_h12 or max_gpus>2
    if type(max_gpus) is not int or not 1<=max_gpus<=4:raise ValueError("max_gpus 1..4")
    if screen_upper is not None and (type(screen_upper) is not int or screen_upper<=0):raise ValueError("scenario AC ceiling")
    multi=read("procurement/multigpu-scenarios-2026-12-14.json")
    caps=multi["profiles"][power_profile]
    data=read(INPUT);plan=read(PLAN);compat=read("compatibility/boards-2026-12-14.json")
    hw={r["id"]:r for r in read("hardware/registry.json")};market={r["id"]:r for r in read("marketplace/registry.json")}
    platforms={r["id"]:r for r in data["platforms"]};gpus=gpu_candidates(data,extended)
    if h12_enabled:platforms["H12"]=multi["migration"]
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
        local_compat=compat if platform!="H12" else {**compat,"psu":{**compat["psu"],"offer":"AV-292","rated_dc_w":multi["migration"]["psu_rated_dc_w"]}}
        c=evaluate(platforms[platform],devices,ram,dimms,ssd,local_compat,hw,data["power_assumption"])
        nominal_ac=c["nominal_ac_scenario_w"];nominal_dc=c["nominal_dc_scenario_w"]
        nominal_blocks=list(c["hard_blocks"]);configured=[]
        if caps:
            modified={**hw}
            for g in devices:
                h=g["hardware_id"];limit=caps.get(h);original=hw[h].get("nominal_gpu_w")
                if limit is not None:
                    if type(limit) is not int or original is None or not 0<limit<=original:raise ValueError("invalid cap assumption")
                    modified[h]={**hw[h],"nominal_gpu_w":limit}
                configured.append(limit)
            c=evaluate(platforms[platform],devices,ram,dimms,ssd,local_compat,modified,data["power_assumption"])
            c["hard_blocks"]=[x.replace("nominal_","assumed_cap_") for x in c["hard_blocks"]]
            c["unknown_gates"]=[x.replace("nominal_","assumed_cap_") for x in c["unknown_gates"]]+["cap_support_and_sustained_plateau_unverified"]
        else:configured=[None]*len(devices)
        c["scenario_ac_w"]=c["nominal_ac_scenario_w"];c["scenario_dc_w"]=c["nominal_dc_scenario_w"]
        c["nominal_ac_scenario_w"]=nominal_ac;c["nominal_dc_scenario_w"]=nominal_dc;c["nominal_hard_blocks"]=nominal_blocks
        c["assumed_gpu_caps_w"]=configured;c["power_profile"]=power_profile;c["psu_rated_dc_w_reference"]=local_compat["psu"]["rated_dc_w"]
        if len(devices)>min(max_gpus,multi["max_gpus_by_platform"].get(platform,2)):c["hard_blocks"].append("platform_planning_gpu_count_limit")
        if screen_upper is not None and (c["scenario_ac_w"] is None or c["scenario_ac_w"][1]>screen_upper):c["hard_blocks"].append("scenario_upper_ac_screen")
        if not allow_alternate_backend and any(g["backend"]!="CUDA" for g in devices):c["hard_blocks"].append("cuda_primary_policy")
        pools=[hw[g["hardware_id"]]["vram_gib"] for g in devices]
        tier2=len(ids)==2 and 24<=sum(pools)<=(48 if tier2_only else 96) and 128<=ram<=256 and 2<=ssd<=4
        tier3=1<=len(ids)<=max_gpus and 48<=sum(pools)<=96 and ram==256 and 8<=ssd<=16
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
        # One change per edge. Pair replacement is allowed only if per-card capacity increases.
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
        if len(ids)>=2:
            for old in sorted(set(ids)):
                oldcap=hw[gpus[old]["hardware_id"]]["vram_gib"]
                for i,g in gpus.items():
                    if hw[g["hardware_id"]]["vram_gib"]<=oldcap:continue
                    new=list(ids);new.remove(old);new.append(i)
                    cost=price(g["offer"]);extra=plan["allowances"]["v100_duct_cable"] if "v100_duct_cable" in g["allowances"] else [0,0]
                    yield edge((platform,tuple(sorted(new)),ram,dimms,ssd,storage),"replace_gpu_in_pair",cost+extra[0],cost+extra[1],{g["offer"]:1},["gpu"],["shipping_installation","thermal_and_psu_changes","stock_and_exact_sku","repeat_offer_price_if_applicable"])
        if 2<=len(ids)<min(max_gpus,multi["max_gpus_by_platform"].get(platform,2)):
            for i,g in gpus.items():
                cost=price(g["offer"]);extra=plan["allowances"]["v100_duct_cable"] if "v100_duct_cable" in g["allowances"] else [0,0]
                yield edge((platform,tuple(sorted((*ids,i))),ram,dimms,ssd,storage),"add_gpu",cost+extra[0],cost+extra[1],{g["offer"]:1},[],["shipping_installation","thermal_and_psu_changes","stock_and_exact_sku","additional_unit_and_riser_fit_unverified"])
        if ram==64:
            # New homogeneous kit replaces uncertain existing DIMMs, no assumption of mixed kit or resale.
            cost=price("AV-217");yield edge((platform,ids,128,4,ssd,storage),"replace_ram_128",cost,cost,{"AV-217":1},["ram"],["delivery_and_qvl_ecc_population"])
            if platform=="X99-PARTS":
                cost=price("AV-211",4);yield edge((platform,ids,128,8,ssd,storage),"add_matching_ram_128",cost,cost,{"AV-211":4},[],["matching_part_revision_and_rank","additional_stock_and_ecc_test","delivery"])
        if ram in (64,128):
            # 8 x32 GiB, historical per-module offer, re-populate all four/eight channels as applicable.
            cost=price("AV-310",8);yield edge((platform,ids,256,8,ssd,storage),"replace_ram_256",cost,cost,{"AV-310":8},["ram"],["delivery_and_qvl_ecc_population"])
            if platform=="SP3" and ram==128 and dimms==8:
                cost=price("AV-211",8);yield edge((platform,ids,256,16,ssd,storage),"add_matching_ram_256",cost,cost,{"AV-211":8},[],["additional_eight_modules_not_confirmed","matching_part_revision_rank_and_2dpc_clock","delivery_and_ecc_test"])
        if ssd==1:
            cost=price("RT-006");yield edge((platform,ids,ram,dimms,2,storage+"+KC3000"),"add_ssd_1tb",cost,cost,{"RT-006":1},[],["port_adapter_heatsink_and_delivery","boot_and_lane_sharing"])
        if tier2_only and extended and ssd in (1,2):
            cost=price("RT-010");yield edge((platform,ids,ram,dimms,4,"KC3000-4TB"),"replace_storage_4tb",cost,cost,{"RT-010":1},["storage"],["boot_migration_and_endurance_check","delivery_and_heatsink"])
        if not tier2_only and ssd in (1,2):
            cost=price("RT-010",2);yield edge((platform,ids,ram,dimms,8,"2xKC3000-4TB"),"replace_storage_8tb",cost,cost,{"RT-010":2},["storage"],["two_units_stock","ports_adapters_heatsinks_and_migration"])
        if platform not in ("SP3","H12"):
            # A conservative platform migration: no RAM/case/cooler transfer assumed; retain GPU and SSD only.
            target=max(128,ram)
            q=8;rid="AV-211" if target==128 else "AV-310"
            cost=price("AV-286")+price(rid,q)
            ranges=[plan["allowances"][k] for k in ("sp3_cooler","sp3_case")]
            yield edge(("SP3",ids,target,q,ssd,storage),"migrate_sp3",cost+sum(x[0] for x in ranges),cost+sum(x[1] for x in ranges),
                       {"AV-286":1,rid:q},["board_cpu","ram","case","cooler"],["delivery","psu_reuse_and_case_fit","gpu_and_ssd_revalidation"])
        if h12_enabled and platform!="H12":
            target=max(128,ram);rid="AV-211" if target==128 else "AV-310"
            cost=price("AV-292")+price(rid,8)
            yield edge(("H12",ids,target,8,ssd,storage),"migrate_h12",cost,cost,{"AV-292":1,rid:8},["board_cpu","ram","case","cooler","psu"],["bundle_condition_and_exact_contents","delivery","multi_gpu_chassis_riser_and_cable_fit","gpu_and_ssd_revalidation"])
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
    for tier in ((2,) if tier2_only else (2,3)):
        for scope in ("same_platform","allow_migration","sp3_destination")+(("h12_destination",) if h12_enabled else ()):
            options=[s for s,n in seen.items() if n[f"tier{tier}_capacity_target"] and not n["compatibility"]["hard_blocks"] and (scope=="allow_migration" or (scope=="same_platform" and s[0]==start[0]) or (scope=="sp3_destination" and s[0]=="SP3") or (scope=="h12_destination" and s[0]=="H12"))]
            goals[f"tier{tier}_{scope}"]=path(min(options,key=lambda s:(best[s],s))) if options else None
    # Explicit staged route from the selected cheapest Tier2 state, not the global direct Tier3 path.
    # Reuse graph edges and shortest path with existing node identity; no double-count of starting capital.
    tier2=goals["tier2_same_platform"]
    if tier2 and not tier2_only:
        target=tier2["target"]
        anchor=(target["platform"],tuple(target["gpu_offers"]),target["ram_gib"],target["dimm_count"],target["storage_tb"],target["storage_layout"])
        staged_best={anchor:(0,0)};staged_prev={};sq=[(0,0,anchor)]
        while sq:
            c,n,u=heapq.heappop(sq)
            if staged_best[u]!=(c,n):continue
            for v,e in edges(u):
                if node(v)["compatibility"]["hard_blocks"]:continue
                key=(c+e["known_parts_cost_range_rub"][1],n+len(e["replaced_component_groups"]))
                if key<staged_best.get(v,(float("inf"),float("inf"))):
                    staged_best[v]=key;staged_prev[v]=(u,e);heapq.heappush(sq,(*key,v))
        options=[v for v in staged_best if node(v)["tier3_capacity_target"]]
        if options:
            v=min(options,key=lambda v:(staged_best[v],v));end=v;seq=[]
            while v!=anchor:
                u,e=staged_prev[v];seq.append({"to":node(v),**e});v=u
            seq.reverse();seq=tier2["steps"]+seq
            goals["tier3_via_selected_tier2"]={"target":node(end),"steps":seq,"incremental_known_parts_range_rub":[sum(e["known_parts_cost_range_rub"][i] for e in seq) for i in (0,1)],"initial_planning_range_rub":tier2["initial_planning_range_rub"],"cumulative_initial_plus_known_parts_range_rub":[base[k]+sum(e["known_parts_cost_range_rub"][i] for e in seq) for i,k in enumerate(("cost_low_rub","cost_high_rub"))],"replaced_group_events":sum(len(e["replaced_component_groups"]) for e in seq),"full_lifecycle_cost_rub":None,"purchase_ready":False}
        else:goals["tier3_via_selected_tier2"]=None
    return {"base_id":base_id,"max_gpus":max_gpus,"include_h12":h12_enabled,"tier2_only":tier2_only,"extended":extended,"power_profile":power_profile,"screen_upper_w":screen_upper,"allow_alternate_backend":allow_alternate_backend,"base_planning_eligible":base["planning_eligible"],"start":node(start),
            "nodes":list(seen.values()),"edges":all_edges,"goals":goals,
            "summary":{"reachable_nodes":len(seen),"evaluated_edges":len(all_edges),"blocked_edges":sum(bool(e["hard_blocks"]) for e in all_edges),"verified_paths":0},
            "scope":"Bounded configured GPU count, CUDA default, historical known-parts high-cost minimization then replacement count. Direct target and route via selected Tier2 differ. Capacity targets only, not speed, context or verified fit. No resale, no omitted cost assigned zero."}
def main(budget=100000,allow_alternate_backend=False):
    rows=enumerate_boms(budget)
    ids=[r["id"] for r in rows["candidates"] if r["id"] in rows["planning_frontier"]]
    ids.append("SP3-3060-PALIT-NV3")
    return {"graphs":[build(i,budget,allow_alternate_backend) for i in ids],"bridge_examples":[bridge_check(read("compatibility/boards-2026-12-14.json"),g,p,n) for g,p,n in [(["A100 PCIe"]*2,40.64,3),(["RTX 3090"]*2,40.64,1),(["Tesla V100 PCIe 16GB"]*2,40.64,1)]],
            "verified_paths":0}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--base-id");p.add_argument("--allow-alternate-backend",action="store_true");p.add_argument("--budget",type=int,default=100000);p.add_argument("--out",type=Path,default=ROOT/"out/upgrade-graph.json")
    a=p.parse_args();r=build(a.base_id,a.budget,a.allow_alternate_backend) if a.base_id else main(a.budget,a.allow_alternate_backend)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    for g in r.get("graphs",[r]):
        print(json.dumps({"base_id":g["base_id"],**g["summary"],"goals":{k:{"cost":v["cumulative_initial_plus_known_parts_range_rub"],"platform":v["target"]["platform"],"pools":v["target"]["vram_pools_gib"],"gpu_offers":v["target"]["gpu_offers"],"ram":v["target"]["ram_gib"],"storage":v["target"]["storage_tb"],"ac":v["target"]["compatibility"]["nominal_ac_scenario_w"],"replacements":v["replaced_group_events"]} if v else None for k,v in g["goals"].items()}},indent=2))
