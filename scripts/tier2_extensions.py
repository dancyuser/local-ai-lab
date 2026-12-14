"""Explicit historical candidate extension, not a second market registry."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads((ROOT/p).read_text(encoding="utf-8"))
def gpu_candidates(data,extended=False):
    rows=list(data["gpus"])
    if extended:
        extra=read("procurement/tier2-extensions-2026-12-14.json")["gpus"]
        market={m["id"]:m for m in read("marketplace/registry.json")}
        for g in extra:
            m=market[g["offer"]]
            if m["decision"]=="reject" or g["hardware_id"] not in m["hardware_ids"] or type(m["price_rub"]) is not int or m["price_rub"]<=0:raise ValueError("invalid pro quote")
        rows+=extra
    if len({x["id"] for x in rows})!=len(rows):raise ValueError("duplicate GPU id")
    return {x["id"]:x for x in rows}
def offer_review():
    ext=read("procurement/tier2-extensions-2026-12-14.json")
    market={m["id"]:m for m in read("marketplace/registry.json")}
    hw={h["id"]:h for h in read("hardware/registry.json")}
    out=[]
    for g in ext["gpus"]:
        m=market[g["offer"]];h=hw[g["hardware_id"]]
        out.append({"gpu":h["name"],"hardware_id":h["id"],"offer":m["id"],"historical_rub":m["price_rub"],"decision":m["decision"],"vram_gib":h["vram_gib"],"nominal_w":h["nominal_gpu_w"],"ecc_advertised":h.get("ecc_vram_advertised"),"reference_slot_width":h.get("reference_slot_width"),"checkout_verified":False})
    return out+ext["excluded"]
