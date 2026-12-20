"""Budget-specific Pareto sets for comparable workstation candidates."""
import math
from collections import defaultdict
from itertools import product
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPACITIES = {"RTX 3060 12GB": 12, "RTX 3090": 24, "3060-12": 12, "3090-24": 24,
              "4060ti-16": 16, "5060ti-16": 16, "RTX 4060 Ti 16GB": 16,
              "RTX 5060 Ti 16GB": 16, "a4000": 16, "a4500": 20, "a5000": 24}

BUDGETS = (60000, 75000, 100000, 110000, 125000, 150000, 175000,
           200000, 250000, 300000, 350000)
MINIMIZE = ("rub", "watts", "noise_dba", "risk", "tier2_rub", "tco3_rub", "replacements")
MAXIMIZE = ("decode_tps", "prefill_tps", "model_b", "vram_gib", "ram_gbs")
METRICS = MINIMIZE + MAXIMIZE


def optimize(rows, metrics=METRICS):
    """One workload, benchmark protocol and evidence tier per call."""
    metrics = tuple(metrics)
    if "rub" not in metrics or set(metrics) - set(METRICS) - {"ram_gib", "ssd_tbw", "largest_gpu_gib"}:
        raise ValueError("Expected supported criteria including rub")
    missing, points = {}, {}
    for row in rows:
        key = row["id"]
        if key in missing or key in points:
            raise ValueError("Duplicate candidate")
        absent = []
        for metric in metrics:
            value = row.get(metric)
            if value is None:
                absent.append(metric)
            elif (type(value) not in (float, int) or not math.isfinite(value)
                  or value < 0 or (metric == "rub" and value == 0)):
                raise ValueError(metric)
        if absent:
            missing[key] = absent
        else:
            points[key] = tuple(row[m] if m in MINIMIZE else -row[m] for m in metrics)

    # Acquisition cost participates in dominance, so every dominator is
    # affordable whenever its dominated candidate is affordable.
    frontier = sorted(k for k, p in points.items() if not any(
        q != p and all(a <= b for a, b in zip(q, p)) for q in points.values()))
    price = metrics.index("rub")
    budgets = {str(b): [k for k in frontier if points[k][price] <= b] for b in BUDGETS}
    baseline = set(budgets["100000"])
    gains = {}
    for budget in ("110000", "125000"):
        new = sorted(set(budgets[budget]) - baseline)
        improvements = {}
        if baseline and new:
            for i, metric in enumerate(metrics):
                delta = min(points[k][i] for k in baseline) - min(points[k][i] for k in new)
                if delta > 0:
                    improvements[metric] = delta
        gains[budget] = {"new_ids": new, "improvements": improvements if baseline else None}
    return {"metrics": list(metrics), "missing": missing, "budgets": budgets, "gains": gains}


def _projection(rows, scope):
    return dict(scope=scope, purchase_ready=False, candidates=rows, full=optimize(rows),
                capacity=optimize(rows, ("rub", "vram_gib")),
                resources=optimize(rows, ("rub", "vram_gib", "largest_gpu_gib", "ram_gib", "ssd_tbw")))


def _current_choices(offers):
    """A private substitution experiment. One cheapest offer per model, two for dual 3060."""
    grouped = defaultdict(list)
    for offer in offers:
        if len(offer["parts"]) == 1:
            role, model = next(iter(offer["parts"].items()))
            if (role == "gpu" and model in CAPACITIES) or (role, model) == ("ssd", "kc3000-1"):
                grouped[role, model].append(offer)

    def line(item):
        return dict(source="strict_catalog", id=item["id"], quantity=1, unit_rub=item["price_rub"],
                    model=next(iter(item["parts"].values())))

    cards, disks = [], []
    for (role, model), group in sorted(grouped.items()):
        group.sort(key=lambda x: (x["price_rub"], x["id"]))
        if role == "ssd":
            disks.append(("KC3000", line(group[0])))
        else:
            cards.append((model, [line(group[0])]))
            if model == "RTX 3060 12GB" and len(group) > 1:
                cards.append(("2x3060", [line(item) for item in group[:2]]))
    return cards, disks


def reference_baskets(offers=()):
    """Priced hardware only. No inferred prices or imaginary stock for the missing roles."""
    from station_compat import check_station

    def read(path):
        return json.loads((ROOT / path).read_text(encoding="utf-8"))

    market = {r["id"]: r for r in read("marketplace/registry.json")}
    plan = read("procurement/bom-planning-2026-12-14.json")
    inputs = read("procurement/optimizer-inputs-2026-12-14.json")
    storage = {d["id"]: d for d in inputs["storage"]}
    cards = {g["id"]: g for g in inputs["gpus"]}
    hardware = {r["id"]: r["name"] for r in read("hardware/registry.json")}

    def archived(key, model, quantity=1):
        item = market[key]
        if item["decision"] == "reject" or (quantity != 1 and item.get("price_basis") != "per_module"):
            raise ValueError("invalid archived offer " + key)
        return dict(source="marketplace/registry.json", id=key, model=model, observed=item["observed"],
                    quantity=quantity, unit_rub=item["price_rub"], decision=item["decision"],
                    budget_eligible=item.get("budget_eligible"), availability=item.get("availability"))

    def observed(key, model):
        item = plan["observations"][key]
        return dict(source="procurement/bom-planning-2026-12-14.json", id=key, model=model,
                    kind=item["kind"], quantity=1, unit_rub=item["rub"])

    def card(key):
        item = cards[key]
        if item["hardware_id"] not in market[item["offer"]]["hardware_ids"]:
            raise ValueError("GPU offer mismatch")
        return archived(item["offer"], hardware[item["hardware_id"]])

    gpus = [(key, [card(key)]) for key in ("3060-PALIT", "3060-GIGABYTE", "4060TI", "5060TI", "3090")]
    gpus.append(("2x3060", [card("3060-PALIT"), card("3060-GIGABYTE")]))
    disks = [("NV3", observed("nv3", "Kingston NV3 1TB")),
             ("KC3000", archived(storage["KC3000"]["offer"], "Kingston KC3000 1TB"))]
    base = dict(board="X99-F8", cpu="E5-2673 v4", cooler="Snowman MT6-V3",
                psu="DeepCool PQ1000G", case="Montech Air 903 Max")

    def scenarios(prefix, gpu_choices, ssd_choices):
        rows = []
        for dimms, (gpu_id, gpu), (ssd_id, disk) in product((4, 8), gpu_choices, ssd_choices):
            if len(gpu) == 2 and dimms < 8:
                continue  # same 128 GiB floor as the dual-card constructor
            parts = dict(base, ram=f"DDR4 RDIMM {dimms}x16GB 2133", ssd=disk["model"], gpu=gpu[0]["model"])
            if len(gpu) == 2:
                parts["gpu2"] = gpu[1]["model"]
            check = check_station(parts)
            if check["status"] == "incompatible":
                continue
            lines = [archived("AV-073", "X99-F8 + E5-2673 v4 + Snowman MT6-V3"),
                     archived("AV-211", "Micron 16GB DDR4 RDIMM 2133", dimms),
                     archived("RT-004", base["psu"]), observed("case", base["case"]), disk, *gpu]
            if len({(p["source"], p["id"]) for p in lines}) != len(lines):
                raise ValueError("duplicate offer")
            if any(type(p["unit_rub"]) is not int or p["unit_rub"] <= 0 for p in lines):
                raise ValueError("unpriced hardware")
            total = sum(p["quantity"] * p["unit_rub"] for p in lines)
            unknowns = set(check["unknowns"]) | set(inputs["required_gates"])
            if any(line.get("budget_eligible") is False for line in lines):
                unknowns.add("excluded_from_confirmed_budget")
            if storage[ssd_id]["scope"] == "boot_only_candidate":
                unknowns.add("dedicated_offload_storage_not_included")
            rows.append(dict(id=f"{prefix}-{dimms * 16}-{gpu_id}-{ssd_id}", parts=parts, rub=total,
                             gpu=[c["model"] for c in gpu], ram_gib=dimms * 16,
                             vram_gib=sum(CAPACITIES[c["model"]] for c in gpu),
                             largest_gpu_gib=max(CAPACITIES[c["model"]] for c in gpu),
                             ssd_tbw=storage[ssd_id]["tbw"], compatibility=check["status"],
                             purchase_ready=False, unknowns=sorted(unknowns), breakdown=lines))
        return sorted(rows, key=lambda r: (r["rub"], r["id"]))

    current_cards, current_disks = _current_choices(offers)
    return (_projection(scenarios("archive", gpus, disks), "historical_hardware_only"),
            _projection(scenarios("mixed", current_cards, current_disks),
                        "historical_base_with_strict_gpu_and_ssd"))


def from_builds(builds):
    rows = []
    for tier in ("tier1", "tier2"):
        for index, build in enumerate(builds[tier], 1):
            parts = build["parts"]
            cards = [parts["gpu"]]
            if "gpu2" in parts:
                cards.append(parts["gpu2"])
            sizes = [CAPACITIES.get(card) for card in cards]
            rows.append(dict(id=f"{tier}-{index}", rub=build["total_rub"],
                             gpu=cards, ram_gib=build["ram_gb"], compatibility=build["status"],
                             largest_gpu_gib=None if None in sizes else max(sizes),
                             vram_gib=None if None in sizes else sum(sizes)))
    reference, mixed = reference_baskets(builds.get("offers", ()))
    return dict(review_only=True, eligible=builds["eligible"], candidates=rows,
                coverage=builds.get("coverage", {}), reference=reference, mixed=mixed,
                missing_tier1=builds["missing_tier1"], missing_tier2=builds["missing_tier2"],
                full=optimize(rows), capacity=optimize(rows, ("rub", "vram_gib")),
                pools=optimize(rows, ("rub", "vram_gib", "largest_gpu_gib")),
                scope=("10 cheapest per tier plus the cheapest admissible basket per GPU layout."
                       if "offers" in builds else "Limited to the input builder selection."))


def report(db, now=None):
    from avito_builder import build_from_db
    return from_builds(build_from_db(db, now, include_offers=True))
