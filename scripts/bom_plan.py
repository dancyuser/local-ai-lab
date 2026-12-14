"""Planning ranges only; no verified purchase price or fit."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def calculate(base, market, plan):
    prices = {r["id"]:r["price_rub"] for r in market}
    p = plan["observations"]
    a = plan["allowances"]
    common = ["shipping_installation","meter","misc"]
    out = []
    def add(id, subtotal, allowances, note):
        low = subtotal + sum(a[k][0] for k in allowances)
        high = subtotal + sum(a[k][1] for k in allowances)
        out.append(dict(id=id, scenario_subtotal_rub=subtotal, planning_low_rub=low,
                        planning_high_rub=high, below_budget_low=low<=100000,
                        below_budget_high=high<=100000, purchase_ready=False, note=note))
    for b in base["candidates"]:
        subtotal = sum(i["quantity"]*i["unit_rub"] for i in b["items"] if i["unit_rub"] is not None)
        for i in b["items"]:
            if i["market_id"] and prices[i["market_id"]]!=i["unit_rub"]:
                raise ValueError("price mismatch "+i["market_id"])
        is_sp3=b["id"].startswith("SP3")
        extra=common+ (["sp3_cooler","sp3_case"] if is_sp3 else [])
        if "V100" in b["id"]:
            extra=extra+["v100_duct_cable"]
        add(b["id"],subtotal+(0 if is_sp3 else p["case"]["rub"]),extra,
            "Original SSD; case fit and all quotes unverified.")
        add(b["id"]+"-NV3",subtotal-prices["RT-006"]+p["nv3"]["rub"]+(0 if is_sp3 else p["case"]["rub"]),extra,
            "Lower-endurance boot SSD scenario only; verify UEFI and sustained writes.")
    for b in plan["variants"]:
        subtotal=sum(prices[k] for k in b["market_ids"])+p["nv3"]["rub"]+p["case"]["rub"]
        add(b["id"]+"-NV3",subtotal,common,b["note"])
    return out

def main():
    base=json.loads((ROOT/"procurement/bom-candidates-2026-12-14.json").read_text(encoding="utf-8"))
    market=json.loads((ROOT/"marketplace/registry.json").read_text(encoding="utf-8"))
    plan=json.loads((ROOT/"procurement/bom-planning-2026-12-14.json").read_text(encoding="utf-8"))
    return calculate(base,market,plan)

if __name__=="__main__":
    result=main()
    out=ROOT/"out/bom-planning.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2))
