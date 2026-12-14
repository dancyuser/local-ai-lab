"""Resale-aware search over the existing directed upgrade graph.
Historical prices and hypothetical net recovery rates, not appraisals.
"""
import argparse
import json
from collections import Counter,defaultdict
from pathlib import Path
from bom_optimizer import read,INPUT,PLAN,enumerate_boms
from upgrade_graph import build
from tier2_extensions import gpu_candidates
ROOT=Path(__file__).resolve().parents[1]
POLICY="procurement/resale-policy-2026-12-14.json"
CATEGORIES={"gpu","ram","storage","platform","case"}

def state(x):
    if isinstance(x,dict):return (x["platform"],tuple(x["gpu_offers"]),x["ram_gib"],x["dimm_count"],x["storage_tb"],x["storage_layout"])
    return (x[0],tuple(x[1]),*x[2:])
def lot(offer,category,basis,groups):
    if category not in CATEGORIES or type(basis) is not int or basis<=0 or not groups:raise ValueError("invalid lot")
    return (offer,category,basis,tuple(sorted(groups)))
def initial_lots(base,data,market,plan):
    p=next(x for x in data["platforms"] if x["id"]==base["platform_id"])
    g=next(x for x in data["gpus"] if x["id"]==base["gpu_id"])
    # Bundle groups reflect only explicit listing scope; no invented allocation.
    groups={"MR9D":("board_cpu","ram"),"X99-PARTS":("board_cpu","cooler"),"X99-BUNDLE":("board_cpu","ram","cooler"),"SP3":("board_cpu",)}
    if p["id"] not in groups:raise ValueError("unsupported base")
    out=[]
    for o in p["offers"]:
        oid=o["id"];is_ram=oid=="AV-211"
        out.append(lot(oid,"ram" if is_ram else "platform",market[oid]["price_rub"]*o["qty"],("ram",) if is_ram else groups[p["id"]]))
    out.append(lot(g["offer"],"gpu",market[g["offer"]]["price_rub"],("gpu:"+g["id"],)))
    out.append(lot("RT-006" if base["storage_id"]=="KC3000" else "obs:nv3","storage",market["RT-006"]["price_rub"] if base["storage_id"]=="KC3000" else plan["observations"]["nv3"]["rub"],("storage",)))
    if p["id"]!="SP3":out.append(lot("obs:case","case",plan["observations"]["case"]["rub"],("case",)))
    return tuple(sorted(out))

def validate_rates(rates):
    if set(rates)!=CATEGORIES or any(type(x) is not int or not 0<=x<=10000 for x in rates.values()):raise ValueError("net recovery basis points 0..10000 for all categories")

def transition(lots,u,v,e,gpus,market,rates):
    """Retire exact lots; for indivisible bundles retain removed parts until last group retires."""
    validate_rates(rates)
    action=e["action"];old,new=Counter(u[1]),Counter(v[1]);removed=old-new;added=new-old
    dispose=set(e["replaced_component_groups"])-{"gpu"};out=[];sales=[]
    def credit(x):
        offer,cat,basis,groups=x
        proceeds=basis*rates[cat]//10000
        sales.append({"acquired_offer_id":offer,"category":cat,"historical_basis_rub":basis,"net_recovery_bps":rates[cat],
                      "hypothetical_net_receipt_rub":proceeds,"actual_receipt_rub":None,"sale_verified":False})
    for x in lots:
        oid,cat,basis,groups=x
        if cat=="gpu" and len(groups)==1:
            gid=groups[0].removeprefix("gpu:")
            if removed[gid]>0:removed[gid]-=1;credit(x);continue
        remainder=tuple(g for g in groups if g not in dispose)
        if not remainder:credit(x)
        else:out.append(lot(oid,cat,basis,remainder))
    if any(removed.values()):raise ValueError("untracked retired GPU")
    for gid,q in added.items():
        oid=gpus[gid]["offer"]
        for _ in range(q):out.append(lot(oid,"gpu",market[oid]["price_rub"],("gpu:"+gid,)))
    for oid,q in e["offer_quantities"].items():
        if oid in ("AV-211","AV-217","AV-310"):cat,groups="ram",("ram",)
        elif oid in ("RT-006","RT-010"):cat,groups="storage",("storage",)
        elif oid=="AV-286":cat,groups="platform",("board_cpu",)
        elif oid=="AV-292":cat,groups="platform",("board_cpu","case","cooler","psu")
        elif oid in {gpus[i]["offer"] for i in added}:continue
        else:raise ValueError("untracked purchase "+oid)
        out.append(lot(oid,cat,market[oid]["price_rub"]*q,groups))
    # Every newly acquired tracked lot uses the original purchase quote; all other allowances are excluded from sale.
    return tuple(sorted(out)),sales

def schedule(initial_high,steps,initial_cash,monthly_savings,delay=1,max_months=240):
    if any(type(v) is not int or v<0 for v in (initial_high,initial_cash,monthly_savings,delay,max_months)):raise ValueError("nonnegative integers")
    if initial_high>initial_cash:return {"status":"initial_purchase_not_affordable","months_to_target":None}
    cash=initial_cash-initial_high;month=0;pending=defaultdict(int);events=[]
    def advance():
        nonlocal cash,month
        month+=1;cash+=monthly_savings+pending.pop(month,0)
    for step in steps:
        need=step["known_parts_cost_range_rub"][1]
        while cash<need and month<max_months:advance()
        if cash<need:return {"status":"not_affordable_within_horizon","months_to_target":None,"events":events}
        cash-=need
        receipt=step["hypothetical_net_receipt_rub"];due=month+delay
        if delay:pending[due]+=receipt
        else:cash+=receipt
        events.append({"month":month,"action":step["action"],"gross_high_rub":need,"sale_receipt_rub":receipt,"receipt_due_month":due,"cash_after_purchase_and_same_month_receipts_rub":cash})
    return {"status":"scenario_affordable_known_costs_only","months_to_target":month,"cash_at_target_rub":cash,"pending_resale_at_target_rub":sum(pending.values()),"events":events,
            "scope":"Fixed path, greedy earliest whole purchase, no borrowing; hypothetical sale receipts delayed, no missing costs or operating expenses included."}

def optimize(base_id,rates,budget=100000,ac_upper=None,graph=None,monthly_savings=30000,sale_delay=1,include_target_paths=False):
    validate_rates(rates)
    if ac_upper is not None and (type(ac_upper) is not int or ac_upper<=0):raise ValueError("AC ceiling")
    data=read(INPUT);plan=read(PLAN);market={x["id"]:x for x in read("marketplace/registry.json")}
    base=next(x for x in enumerate_boms(budget)["candidates"] if x["id"]==base_id)
    graph=build(base_id,budget) if graph is None else graph
    gpus=gpu_candidates(data,graph.get("extended",False))
    if graph["base_id"]!=base_id:raise ValueError("graph identity")
    nodes={state(n):n for n in graph["nodes"]};start=state(graph["start"]);edges=defaultdict(list)
    def allowed(n):
        c=n["compatibility"];ac=c.get("scenario_ac_w",c["nominal_ac_scenario_w"])
        return not c["hard_blocks"] and (ac_upper is None or ac is not None and ac[1]<=ac_upper)
    for e in graph["edges"]:
        u,v=state(e["from"]),state(e["to"])
        if not e["hard_blocks"] and v in nodes and allowed(nodes[v]):edges[u].append((v,e))
    # The graph is acyclic: migration, GPU count/capacity, RAM or storage strictly increases.
    def order(s):
        n=nodes[s]
        return ({"SP3":1,"H12":2}.get(s[0],0),len(s[1]),n["aggregate_vram_capacity_gib"],s[2],s[4],s)
    for u,links in edges.items():
        if any(order(v)<=order(u) for v,e in links):raise ValueError("nonmonotone graph")
    # State + full remaining lot inventory + reached any Tier2. Keep label with least net high cost.
    # Unlike Dijkstra, DAG relaxation permits negative net edges from large bundle sales.
    labels=defaultdict(dict);first=(initial_lots(base,data,market,plan),False)
    if allowed(nodes[start]):labels[start][first]=(0,0,0,())
    for u in sorted(nodes,key=order):
        for (lots,visited),(net,gross,replacements,steps) in list(labels[u].items()):
            for v,e in edges[u]:
                new,sales=transition(lots,u,v,e,gpus,market,rates)
                receipt=sum(x["hypothetical_net_receipt_rub"] for x in sales)
                high=e["known_parts_cost_range_rub"][1]
                key=(new,visited or nodes[v]["tier2_capacity_target"])
                entry=(net+high-receipt,gross+high,replacements+len(e["replaced_component_groups"]),
                       steps+({**e,"to":nodes[v],"resale_lots":sales,"hypothetical_net_receipt_rub":receipt},))
                prior=labels[v].get(key)
                if prior is None or entry[:3]<prior[:3]:labels[v][key]=entry
    def result(candidates):
        if not candidates:return None
        n,lots,visited,entry=min(candidates,key=lambda x:x[3][:3])
        net,gross,replacements,steps=entry
        receipt=gross-net
        low=sum(e["known_parts_cost_range_rub"][0] for e in steps)
        return {"target":n,"steps":steps,"visited_tier2":visited,"gross_capital_range_rub":[base["cost_low_rub"]+low,base["cost_high_rub"]+gross],
                "hypothetical_net_resale_rub":receipt,"net_capital_range_rub":[base["cost_low_rub"]+low-receipt,base["cost_high_rub"]+net],
                "retained_tracked_historical_basis_rub":sum(x[2] for x in lots),"replaced_group_events":replacements,
                "cash_flow":schedule(base["cost_high_rub"],steps,budget,monthly_savings,sale_delay),
                "verified_resale_rub":None,"full_tco_rub":None,"purchase_ready":False}
    goals={}
    all_labels=[(nodes[s],lots,visited,entry) for s,ls in labels.items() for (lots,visited),entry in ls.items()]
    for tier in ((2,) if graph.get("tier2_only") else (2,3)):
        for scope in ("same_platform","allow_migration","sp3_destination")+(("h12_destination",) if graph.get("include_h12",graph.get("max_gpus",2)>2) else ()):
            goals[f"tier{tier}_{scope}"]=result([x for x in all_labels if x[0][f"tier{tier}_capacity_target"] and (scope=="allow_migration" or (scope=="same_platform" and x[0]["platform"]==start[0]) or (scope=="sp3_destination" and x[0]["platform"]=="SP3") or (scope=="h12_destination" and x[0]["platform"]=="H12"))])
    if not graph.get("tier2_only"):goals["tier3_via_any_tier2"]=result([x for x in all_labels if x[0]["tier3_capacity_target"] and x[2]])
    targets={}
    if include_target_paths:
        by_state=defaultdict(list)
        for x in all_labels:
            if x[0]["tier2_capacity_target"]:by_state[state(x[0])].append(x)
        targets={str(k):result(v) for k,v in sorted(by_state.items())}
    return {"base_id":base_id,"rates":rates,"modeled_ac_upper_w":ac_upper,"initial_cash_rub":budget,"monthly_savings_rub":monthly_savings,"sale_delay_months":sale_delay,
            "labels":len(all_labels),"goals":goals,"tier2_target_paths":list(targets.values()),"scope":"Minimize net historical high known capital cost then gross and replacements; globally optimal only within bounded existing DAG and specified static rates. Cash flow post-evaluated, not time-optimal; no confirmed resale or performance."}

def reprice_path(base_id,path,rates,budget=100000):
    """Re-evaluate exact old route for apples-to-apples comparison, independent of reoptimization."""
    if path is None:return None
    data=read(INPUT);plan=read(PLAN);market={x["id"]:x for x in read("marketplace/registry.json")};gpus={x["id"]:x for x in data["gpus"]}
    base=next(x for x in enumerate_boms(budget)["candidates"] if x["id"]==base_id)
    p=next(x for x in data["platforms"] if x["id"]==base["platform_id"])
    u=(base["platform_id"],(base["gpu_id"],),base["ram_gib"],p["dimm_count"],1,base["storage_id"])
    lots=initial_lots(base,data,market,plan);sales=[]
    for e in path["steps"]:
        v=state(e["to"]);lots,rows=transition(lots,u,v,e,gpus,market,rates);sales+=rows;u=v
    gross=path["cumulative_initial_plus_known_parts_range_rub"];receipt=sum(s["hypothetical_net_receipt_rub"] for s in sales)
    return {"gross_rub":gross,"net_resale_rub":receipt,"net_rub":[v-receipt for v in gross],"resale_lots":sales}
def run(base_id,budget,monthly_savings,sale_delay,ac_upper):
    graph=build(base_id,budget);scenarios=[]
    for s in read(POLICY)["scenarios"]:
        r=optimize(base_id,s["net_recovery_bps"],budget,ac_upper,graph,monthly_savings,sale_delay)
        r["scenario_id"]=s["id"]
        r["old_direct_repriced"]=reprice_path(base_id,graph["goals"]["tier3_allow_migration"],r["rates"],budget)
        r["old_staged_repriced"]=reprice_path(base_id,graph["goals"]["tier3_via_selected_tier2"],r["rates"],budget)
        scenarios.append(r)
    return {"scenarios":scenarios,"verified_sale_count":0}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--base-id",default="MR9D-3060-PALIT-NV3");p.add_argument("--budget",type=int,default=100000)
    p.add_argument("--monthly-savings",type=int,default=30000);p.add_argument("--sale-delay",type=int,default=1);p.add_argument("--modeled-ac-upper",type=int);p.add_argument("--out",type=Path,default=ROOT/"out/lifecycle.json")
    a=p.parse_args();r=run(a.base_id,a.budget,a.monthly_savings,a.sale_delay,a.modeled_ac_upper)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    for s in r["scenarios"]:
        print(json.dumps({"scenario":s["scenario_id"],"labels":s["labels"],
                          "old_direct_net":s["old_direct_repriced"]["net_rub"] if s["old_direct_repriced"] else None,
                          "old_staged_net":s["old_staged_repriced"]["net_rub"] if s["old_staged_repriced"] else None,
                          "goals":{k:{"gross":v["gross_capital_range_rub"],"net":v["net_capital_range_rub"],"resale":v["hypothetical_net_resale_rub"],"months":v["cash_flow"]["months_to_target"],"gpu":v["target"]["gpu_offers"],"platform":v["target"]["platform"],"actions":[e["action"] for e in v["steps"]]} if v else None for k,v in s["goals"].items()}},ensure_ascii=False))
