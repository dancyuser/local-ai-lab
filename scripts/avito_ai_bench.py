"""Index reported community measurements by exact homogeneous GPU topology."""
import argparse
import json
import math
import re
from pathlib import Path

SNAPSHOTS = Path(__file__).resolve().parents[1] / "benchmarks/community/snapshots"
EXTERNAL = SNAPSHOTS.parents[1] / "affordable" / "measurements.jsonl"
CAPACITY = {"rtx3060": 12, "rtx4060ti": 16, "rtx5060ti": 16, "rtx3090": 24,
            "rtxa4000": 16, "rtxa4500": 20, "rtxa5000": 24}


def normalize(name):
    key = re.sub(r"[ _-]", "", name.lower())
    return key.removeprefix("nvidia").removeprefix("geforce")


def measurements(gpu, count=1, snapshots=SNAPSHOTS, vram=None):
    """Keep distinct protocols separate. Never scale a single GPU result."""
    seen = set()
    expected = CAPACITY.get(normalize(gpu)) if vram is None else vram
    paths = sorted(snapshots.glob("*.jsonl"))
    if snapshots == SNAPSHOTS:
        paths.append(EXTERNAL)
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if "reviewed-v1" not in line and not path.name.startswith(("basalt-", "strata-")):
                    continue
                row = json.loads(line)
                d = row.get("data") or {}
                if (row.get("source") == "strata" and d.get("format") == "reviewed-v1"
                        and not d.get("original_url") and row.get("repository") == "Niko1221/Strata"
                        and re.fullmatch("[0-9a-f]{40}", row.get("revision", ""))
                        and row.get("path","").startswith("docs/bench-results/")):
                    d["original_url"] = f"https://github.com/{row['repository']}/blob/{row['revision']}/{row['path']}"
                if row.get("source") == "basalt" and d.get("commit"):
                    d = dict(d, format="reviewed-v1", status="reported", evidence_class="B",
                             engine="Basalt", engine_version=d["commit"], protocol=d.get("preset"),
                             original_url=f"https://github.com/{row['repository']}/blob/{row['revision']}/{row['path']}",
                             metrics=[dict(metric="decode", unit="tok/s", value=d.get(f"decode_{task}_tps"),
                                           workload=task) for task in ("conv", "prose", "struct")])
                if row.get("source") == "strata" and d.get("schema") == 1:
                    machine = d.get("machine", {})
                    names = machine.get("gpu") or []
                    memory = machine.get("gpu_vram_mib")
                    if len(names) != 1 or not isinstance(memory, (int, float)) or memory <= 0:
                        continue
                    chat = next((v["chat"] for v in d.values()
                                 if isinstance(v, dict) and isinstance(v.get("chat"), dict)
                                 and "decode_tps" in v["chat"]), {})
                    speed = chat.get("decode_tps") or {}
                    if chat.get("failed_requests") != 0 or not isinstance(speed, dict) or not speed.get("n"):
                        continue
                    d = dict(machine, format="reviewed-v1", status="reported", evidence_class="B",
                             engine="Strata", protocol="schema 1 chat median",
                             quant=machine.get("quant") or "?",
                             gpus=[dict(name=names[0], vram_gib=memory / 1024)],
                             original_url=f"https://github.com/{row['repository']}/blob/{row['revision']}/{row['path']}",
                             metrics=[dict(metric="decode", unit="tok/s", value=speed.get("median"),
                                           workload=f"chat median n={speed['n']}",
                                           actual_tokens=(chat.get("prompt_tokens") or {}).get("median"))])
                devices = d.get("gpus") or []
                if (d.get("format") != "reviewed-v1" or d.get("status") != "reported"
                        or d.get("evidence_class") not in ("A", "B") or d.get("failures")
                        or not devices or len(devices) != count
                        or not all(normalize(g["name"]) == normalize(gpu)
                                   and type(g.get("vram_gib")) in (int, float)
                                   and g["vram_gib"] > 0 and math.isfinite(g["vram_gib"])
                                   and (expected is None or abs(g["vram_gib"] - expected) < 0.5)
                                   for g in devices)
                        or not all(d.get(k) for k in ("model", "quant", "engine", "engine_version",
                                                      "protocol", "original_url"))
                        or not d["original_url"].startswith("https://")):
                    continue
                for metric in d["metrics"]:
                    speed = metric.get("value")
                    if (metric.get("metric") != "decode" or metric.get("unit") != "tok/s"
                            or type(speed) not in (int, float) or not math.isfinite(speed)
                            or speed <= 0):
                        continue
                    record = {k: d.get(k) for k in ("model", "quant", "engine", "engine_version",
                              "protocol", "cpu", "ram_gib", "gpus", "original_url", "kv",
                              "artifact_revision", "engine_commit", "evidence_class", "notes",
                              "context_tokens", "cpu_sockets", "flash_attention")}
                    record.update(metric=metric, revision=row["revision"], path=row["path"])
                    if path == EXTERNAL:
                        record.update(normalized_sha256=row["normalized_sha256"], source_line=row["source_line"],
                                      decode_sd=d.get("decode_sd"), prefill_sd=d.get("prefill_sd"))
                    else:
                        record["blob_sha"] = row["blob_sha"]
                    identity = json.dumps(record, sort_keys=True)
                    if identity not in seen:
                        seen.add(identity)
                        record["snapshot"] = f"../benchmarks/community/snapshots/{path.name}#L{number}"
                        if path == EXTERNAL:
                            record["snapshot"] = ("https://github.com/dancyuser/local-ai-lab/blob/"
                                                  f"codex/avito-hourly/benchmarks/affordable/{path.name}#L{number}")
                        yield record


def benchmark_markdown(gpu="RTX 3090", count=1):
    rows = list(measurements(gpu, count))
    title = f"{count} × {gpu}"
    if normalize(gpu) in CAPACITY:
        title += f" {CAPACITY[normalize(gpu)]} ГБ"
    if not rows:
        return f"{title} — подходящих внешних замеров генерации нет."
    lines = [f"**{title}**. Внешние замеры генерации, всего {len(rows)}. "
             "Совпадают модель и число GPU. Запуск и скорость на выбранной сборке не проверены.",
             "", "| Модель | Движок | CPU / RAM, ГиБ | Тест / вход, токенов | ток/с |",
             "|---|---|---|---|---:|"]
    def priority(r):
        m = r["metric"]
        return (r["engine"] != "llama.cpp CUDA", not bool(m.get("actual_tokens") and r["ram_gib"] and r["cpu"]),
                r["model"], r["quant"], m.get("actual_tokens") or 0)

    ordered = sorted(rows, key=priority)
    chosen = {}
    for r in ordered:
        chosen.setdefault((r["engine"], r["model"], r["quant"], r["flash_attention"]), r)
    selected = list(chosen.values())[:5]
    selected.extend([r for r in ordered if r not in selected][:5-len(selected)])
    for r in selected:
        m = r["metric"]
        version = str(r["engine_version"])
        if re.fullmatch(r"[a-f0-9]{9,}", version):
            version = version[:8]
        sockets = f"{r['cpu_sockets']} × " if (r["cpu_sockets"] or 0) > 1 else ""
        cells = [f"{r['model']} {r['quant']}", f"{r['engine']} {version}",
                 f"{sockets}{r['cpu'] or '?'} / {r['ram_gib'] or '?'}",
                 f"{m['workload']} / {m.get('actual_tokens') or '?'}",
                 f"[{m['value']}]({r['snapshot']})"]
        lines.append("| " + " | ".join(x.replace("|", "&#124;").replace("\n", " ") for x in cells) + " |")
    lines.append("\nДо пяти примеров из разных протоколов. Знак ? означает отсутствие данных. "
                 "Замеры одного стенда могут относиться к разным нагрузкам.")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gpu")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--vram", type=int, help="nominal GiB per card, exact variant")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.json:
        print(json.dumps(list(measurements(args.gpu, args.count, vram=args.vram)), indent=2))
    elif args.vram:
        parser.error("--vram requires --json")
    else:
        print(benchmark_markdown(args.gpu, args.count))
