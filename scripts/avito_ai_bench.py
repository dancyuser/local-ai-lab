"""Index reported community measurements by exact homogeneous GPU topology."""
import argparse
import json
import math
import re
from pathlib import Path

SNAPSHOTS = Path(__file__).resolve().parents[1] / "benchmarks/community/snapshots"


def normalize(name):
    key = re.sub(r"[ _-]", "", name.lower())
    return key.removeprefix("nvidia").removeprefix("geforce")


def measurements(gpu, count=1, snapshots=SNAPSHOTS):
    """Keep distinct protocols separate. Never scale a single GPU result."""
    seen = set()
    for path in sorted(snapshots.glob("*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if "reviewed-v1" not in line and not path.name.startswith(("basalt-", "strata-")):
                    continue
                row = json.loads(line)
                d = row.get("data") or {}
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
                                   and g.get("vram_gib") for g in devices)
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
                              "artifact_revision", "engine_commit", "evidence_class", "notes")}
                    record.update(metric=metric, revision=row["revision"], blob_sha=row["blob_sha"],
                                  path=row["path"])
                    identity = json.dumps(record, sort_keys=True)
                    if identity not in seen:
                        seen.add(identity)
                        record["snapshot"] = f"../benchmarks/community/snapshots/{path.name}#L{number}"
                        yield record


def benchmark_markdown(gpu="RTX 3090", count=1):
    rows = list(measurements(gpu, count))
    title = f"{count} × {gpu}"
    if not rows:
        return f"{title} — подходящих внешних замеров генерации нет."
    lines = [f"**{title}**. Внешние замеры генерации, всего {len(rows)}. "
             "Совпадают модель и число GPU. Запуск и скорость на выбранной сборке не проверены.",
             "", "| Модель | Движок | CPU / RAM, ГиБ | Тест / вход, токенов | ток/с |",
             "|---|---|---|---|---:|"]
    def priority(r):
        m = r["metric"]
        return (not bool(m.get("actual_tokens") and r["ram_gib"] and r["cpu"]),
                r["model"], r["quant"], m.get("actual_tokens") or 0)

    for r in sorted(rows, key=priority)[:5]:
        m = r["metric"]
        cells = [f"{r['model']} {r['quant']}", f"{r['engine']} {r['engine_version']}",
                 f"{r['cpu'] or '?'} / {r['ram_gib'] or '?'}",
                 f"{m['workload']} / {m.get('actual_tokens') or '?'}",
                 f"[{m['value']}]({r['snapshot']})"]
        lines.append("| " + " | ".join(x.replace("|", "&#124;").replace("\n", " ") for x in cells) + " |")
    lines.append("\nПоказано до пяти примеров с приоритетом известных CPU, RAM и длины входа. "
                 "Знак ? означает отсутствие данных. Протоколы различаются.")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gpu")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.json:
        print(json.dumps(list(measurements(args.gpu, args.count)), indent=2))
    else:
        print(benchmark_markdown(args.gpu, args.count))
