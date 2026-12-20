"""Scenario-only layer placement for independent sequences, with per-device limits."""
import json

if __package__:
    from .architecture_memory import moe_payload
    from .memory_feasibility import evaluate, GIB
else:
    from architecture_memory import moe_payload
    from memory_feasibility import evaluate, GIB

# Repository, nominal parameters (millions), layers, KV head width, context cap.
MODELS = {
    "8B": ("Qwen/Qwen3-8B", 8200, 36, 128, 40960),
    "14B": ("Qwen/Qwen3-14B", 14800, 40, 128, 40960),
    "32B": ("Qwen/Qwen3-32B", 32800, 64, 128, 40960),
    "70B": ("deepseek-ai/DeepSeek-R1-Distill-Llama-70B", 71000, 80, 128, 131072),
    "120B": ("openai/gpt-oss-120b", 117000, 36, 64, 131072),
}
STATIONS = [((12,), 64), ((16,), 64), ((24,), 128), ((12, 12), 128), ((24, 24), 256)]
BITS = {"Q4_est": 5, "Q8_est": 9, "FP16_est": 16}
GRID = (2048, 4096, 8192, 16384, 32768, 40960, 65536, 98304, 131072)


def calculate(size, gpus, ram, context, *, streams=1, quant="Q4_est", kv_bytes=2,
              gpu_buffer_mib=1024, host_buffer_mib=2048,
              gpu_reserve_mib=1024, host_reserve_mib=8192):
    model, millions, layers, width, cap = MODELS[size]
    if (not gpus or any(type(v) is not int or v <= 0 for v in (*gpus, ram, context, streams, kv_bytes))
            or context > cap or quant not in BITS or kv_bytes not in (1, 2, 4)):
        raise ValueError("invalid capacity, context, sequence count or precision")
    if any(type(v) is not int or v < 0 for v in
           (gpu_buffer_mib, host_buffer_mib, gpu_reserve_mib, host_reserve_mib)):
        raise ValueError("invalid buffer or reserve")
    pools = {f"gpu{i}": gib * GIB for i, gib in enumerate(gpus)}
    pools["host"] = ram * GIB
    buffers = {p: (host_buffer_mib if p == "host" else gpu_buffer_mib) << 20 for p in pools}
    reserve = {p: (host_reserve_mib if p == "host" else gpu_reserve_mib) << 20 for p in pools}
    params = millions * 10**6
    moe = size == "120B"
    payload = moe_payload(params, 5100000000 if moe else params, BITS[quant])
    weight = (payload["all_weights_hypothetical_bytes"] + layers - 1) // layers
    cache = context * streams * 2 * 8 * width * kv_bytes
    remaining = layers
    counts = {}
    for pool, capacity in pools.items():
        available = capacity - buffers[pool] - reserve[pool]
        count = remaining if pool == "host" else min(remaining, max(0, available // (weight + cache)))
        counts[pool] = count
        remaining -= count
    allocations = {
        "weights": {p: n * weight for p, n in counts.items()},
        "kv": {p: n * cache for p, n in counts.items()},
        "runtime_buffers": buffers, "reserve": reserve,
        "draft": {}, "external_table": {}, "architecture_state": {},
    }
    result = evaluate({
        "pools_bytes": pools, "context_tokens": context,
        "components": [{"name": k, "placement_bytes": v, "bytes": sum(v.values())}
                       for k, v in allocations.items()],
    })
    mode = "cpu" if counts["host"] == layers else "hybrid" if counts["host"] else "gpu"
    result.update(model=model, architecture="MoE" if moe else "Dense", quant=quant,
                  effective_bits=BITS[quant], kv_element_bytes=kv_bytes, streams=streams,
                  layers_by_pool=counts, bytes_by_component=allocations,
                  placement=mode if not result["over_capacity_pools"] else "infeasible",
                  source=f"https://huggingface.co/{model}/raw/main/config.json")
    return result


def cell(size, gpus, ram, **options):
    cases = [calculate(size, gpus, ram, c, **options) for c in GRID if c <= MODELS[size][-1]]
    fits = [x for x in cases if x["status"] == "arithmetic_fit_only"]
    gpu = [x for x in fits if x["placement"] == "gpu"]
    selected = (fits or cases[:1])[-1]
    selected["max_gpu_context"] = gpu[-1]["context_tokens"] if gpu else None
    selected["max_context"] = fits[-1]["context_tokens"] if fits else None
    return selected


def report():
    return {"evidence": "hypothetical_equal_layers_full_kv", "purchase_ready": False,
            "context_grid": list(GRID),
            "matrix": [{"gpu_gib": list(g), "ram_gib": r,
                        "models": {s: cell(s, g, r) for s in MODELS}} for g, r in STATIONS]}


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
