"""Conditional DRAM read times and separate, externally reported benchmarks."""
import json
import math
from pathlib import Path

if __package__:
    from .avito_ai_bench import CAPACITY, EXTERNAL
else:
    from avito_ai_bench import CAPACITY, EXTERNAL

SERIES = Path(__file__).resolve().parents[1] / "datasets/station_hybrid.json"

# One socket. Channels and data rates are scenario inputs, not DIMM observations.
PLATFORMS = {
    "X99": ("E5-2680 v4", 4, 2400),
    "SP3": ("EPYC 7302P", 8, 3200),
}
SCENARIOS = {
    "A": ("X99", 64, "rtx3060", 1),
    "B": ("X99", 128, "rtx3060", 1),
    "C": ("SP3", 128, "rtx3060", 1),
    "D": ("X99", 64, "rtx4060ti", 1),
    "E": ("X99", 64, "rtx3060", 2),
    "F": ("X99", 64, "rtx3090", 1),
    "G": ("SP3", 256, "rtx3060", 2),
}


def peak_gbps(channels, mt_s):
    if type(channels) is not int or channels not in (2, 4, 8) or type(mt_s) is not int or mt_s <= 0:
        raise ValueError("Expected 2/4/8 channels and positive integer MT/s")
    return channels * mt_s * 8 / 1000


def screen(scenario, context, kind, *, extra_cpu_layers=0):
    """Synthetic 40 GiB workload. extra_cpu_layers reserves extra layers for CPU."""
    platform, ram, gpu, count = SCENARIOS[scenario]
    cpu, channels, rate = PLATFORMS[platform]
    if type(context) is not int or context <= 0 or kind not in ("dense", "moe"):
        raise ValueError("Invalid context or workload")
    if type(extra_cpu_layers) is not int or not 0 <= extra_cpu_layers <= 40:
        raise ValueError("Invalid layer count")
    if kind == "moe" and extra_cpu_layers:
        raise ValueError("Layer sweep applies only to dense")
    per_card = CAPACITY[gpu] - 2
    kv = context / 8192
    peak = peak_gbps(channels, rate)
    row = dict(scenario=scenario, platform=platform, cpu=cpu, ram_gib=ram,
               gpu=gpu, gpu_count=count, vram_each_gib=CAPACITY[gpu],
               kind=kind, context=context, peak_ram_GB_s=peak, kv_gib=kv,
               measured_tps=None, cost_rub=None, compatibility="unverified")
    if kind == "dense":
        # Each layer owns its corresponding KV fraction.
        layers = min(40, count * int(per_card / (1 + kv / 40)))
        layers = max(0, layers - extra_cpu_layers)
        resident = reads = (40 - layers) * (1 + kv / 40)
        row["gpu_layers"] = layers
    else:
        # Shared 4 GiB + KV on GPU. 36 equal expert groups, one per layer.
        space = per_card - (4 + kv) / count
        if space < 0:
            return dict(row, status="shared_and_kv_exceed_gpu_budget")
        groups = min(36, count * int(space))
        resident = 36 - groups
        reads = resident / 8
        row["cpu_expert_groups"] = resident
    if resident > ram - 12:
        return dict(row, status="host_budget_exceeded")
    return dict(row, status="synthetic_only", host_resident_gib=resident,
                ram_read_gib_per_token=reads,
                ideal_ram_ms_per_token=round(reads * 2**30 / (peak * 1e6), 3))


def affordable():
    """Reuse the two pinned hybrid experiments from the reviewed snapshots."""
    with EXTERNAL.open(encoding="utf-8") as stream:
        for line, raw in enumerate(stream, 1):
            item = json.loads(raw)
            revision = item["revision"]
            if revision == "b15d0d873ec4fcd9e951a07bf02ba9688aa67263":
                series = "xeon_dense"
            elif revision == "ef1984433b56b0893a63ecbfa6f827c9ea97ecc8":
                series = "ada_moe"
            else:
                continue
            d = item["data"]
            if d["status"] != "reported" or d.get("failures") or d["evidence_class"] != "B":
                continue
            for metric in d["metrics"]:
                if metric["metric"] != "decode" or metric["unit"] != "tok/s":
                    continue
                dense = series == "xeon_dense"
                yield dict(
                    series=series, run=metric["workload"] + " c" + str(d["context_tokens"]),
                    source_url=d["original_url"], snapshot=f"benchmarks/affordable/measurements.jsonl#L{line}",
                    evidence="author_table", mode="hybrid", kind="dense" if dense else "moe",
                    cpu=d["cpu"], ram="DDR3" if dense else "32 GB DDR5",
                    gpu=d["gpus"][0]["name"], gpu_count=len(d["gpus"]),
                    vram_gib=d["gpus"][0]["vram_gib"], model=d["model"], quant=d["quant"],
                    engine=d["engine"] + " " + d["engine_version"], engine_commit=d["engine_commit"],
                    protocol=d["protocol"], kv=d["kv"], context_limit=d["context_tokens"],
                    prompt_tokens=metric.get("actual_tokens"), pp_test_tokens=512 if dense else None,
                    tg_test_tokens=128 if dense else None, decode_tps=metric["value"],
                    prefill_tps=metric["prefill_tps"], notes=d.get("notes"))


def measurements():
    """A run is one setting or trial, never a unique machine or a forecast."""
    rows = list(affordable())
    data = json.loads(SERIES.read_text(encoding="utf-8"))
    for name, group in data.items():
        runs = group.pop("runs")
        for run in runs:
            rows.append(dict(group, **run, series=name))
    seen = set()
    for row in rows:
        key = row["series"], row["run"]
        if key in seen or not row["source_url"].startswith("https://"):
            raise ValueError(f"Duplicate or unsourced run {key}")
        seen.add(key)
        if row["evidence"] not in ("author_table", "author_log", "author_estimate"):
            raise ValueError(f"Unknown evidence for {key}")
        if row["kind"] not in ("dense", "moe"):
            raise ValueError(f"Unknown architecture for {key}")
        if row.get("prompt_tokens") and row.get("context_limit"):
            if row["prompt_tokens"] + row.get("generated_tokens", 0) > row["context_limit"]:
                raise ValueError(f"Reported request exceeds context for {key}")
        if row["mode"] not in ("cpu", "gpu", "hybrid", "zero_gpu_layers"):
            raise ValueError(f"Unsupported placement {key}")
        if (type(row["gpu_count"]) is not int or row["gpu_count"] < 0
                or (row["mode"] == "cpu") != (row["gpu_count"] == 0)):
            raise ValueError(f"Invalid active GPU count {key}")
        row.setdefault("prefill_tps", None)
        for field in ("decode_tps", "prefill_tps"):
            v = row[field]
            if field == "prefill_tps" and v is None:
                continue
            if type(v) not in (float, int) or not math.isfinite(v) or v <= 0:
                raise ValueError(f"Invalid {field} for {key}")
    return rows


def comparisons(rows):
    """Only preselected pairs from a single experiment with the same workload."""
    runs = {(row["series"], row["run"]): row for row in rows}
    fields = ("cpu", "ram", "gpu", "model", "quant", "engine", "engine_commit", "protocol",
              "kv", "flash_attention", "kind", "context_limit", "depth_tokens", "prompt_tokens",
              "generated_tokens", "pp_test_tokens", "tg_test_tokens")
    result = []
    for row in rows:
        ref = row.get("compare_to")
        if not ref:
            continue
        base = runs.get((row["series"], ref))
        if (not base or base is row or "author_estimate" in (row["evidence"], base["evidence"])
                or any(row.get(f) != base.get(f) for f in fields)):
            raise ValueError(f"Incompatible baseline for {row['series']} {row['run']}")
        result.append(dict(series=row["series"], baseline=ref, variant=row["run"],
                           decode_change_pct=round(100 * (row["decode_tps"] / base["decode_tps"] - 1), 2),
                           source_url=row["source_url"]))
    return result


def report():
    external = measurements()
    return {
        "evidence": "A-G are synthetic DRAM read floors. External results are author reports only.",
        "source_notes": "docs/station_hybrid.md",
        "external_measurements": external,
        "external_comparisons": comparisons(external),
        "purchase_ready": False,
        "rows": [screen(s, n, k) for s in SCENARIOS
                 for n in (4096, 32768) for k in ("dense", "moe")],
        "layer_sweep_A": [screen("A", 4096, "dense", extra_cpu_layers=i)
                          for i in (0, 4, 9)],
        "ram_peaks_GB_s": [
            dict(channels=c, mt_s=r, peak=peak_gbps(c, r))
            for c in (2, 4, 8) for r in (2133, 2400, 2666, 3200)
        ],
        "pcie_one_way": [
            dict(gen=g, lanes=l, GB_s=round(rate * l * 128 / 130 / 8, 3),
                 ideal_ms_per_64MiB=round(2**26 * 8 * 130 / (rate * l * 128 * 1e6), 3))
            for g, rate in ((3, 8), (4, 16)) for l in (8, 16)
        ],
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
