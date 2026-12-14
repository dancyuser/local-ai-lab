"""Compare expanded conditional planning graphs under nominal and hypothetical cap assumptions."""
import argparse,json
from pathlib import Path
from upgrade_graph import build
from lifecycle_optimizer import optimize
ROOT=Path(__file__).resolve().parents[1]
def run(base,budget=100000,monthly=30000,delay=1,ceilings=(850,1000)):
    rates={k:7000 for k in ("gpu","ram","storage","platform","case")}
    reports=[]
    for profile in ("nominal","assumed_caps"):
        for ceiling in ceilings:
            g=build(base,budget,max_gpus=4,power_profile=profile,screen_upper=ceiling)
            q=optimize(base,rates,budget,ceiling,g,monthly,delay)
            reports.append({"profile":profile,"ceiling_w":ceiling,"graph_summary":g["summary"],"lifecycle":q})
    return {"scenarios":reports,"purchase_ready":False,"scope":"No actual power setting or hardware measurement. Rates, prices and caps are assumptions."}
def compact(r):
    return {"profile":r["profile"],"ceiling_w":r["ceiling_w"],**r["graph_summary"],"labels":r["lifecycle"]["labels"],
            "goals":{k:{"platform":v["target"]["platform"],"gpu":v["target"]["gpu_offers"],"ram":v["target"]["ram_gib"],"storage":v["target"]["storage_tb"],"net":v["net_capital_range_rub"],"gross":v["gross_capital_range_rub"],"resale":v["hypothetical_net_resale_rub"],"months":v["cash_flow"]["months_to_target"],"scenario_ac":v["target"]["compatibility"]["scenario_ac_w"],"nominal_ac":v["target"]["compatibility"]["nominal_ac_scenario_w"]} if v else None for k,v in r["lifecycle"]["goals"].items()}}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--base-id",default="MR9D-3060-PALIT-NV3");p.add_argument("--budget",type=int,default=100000);p.add_argument("--monthly",type=int,default=30000);p.add_argument("--delay",type=int,default=1);p.add_argument("--out",type=Path,default=ROOT/"out/multigpu-planning.json")
    a=p.parse_args();r=run(a.base_id,a.budget,a.monthly,a.delay)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    for x in r["scenarios"]:print(json.dumps(compact(x),ensure_ascii=False))
