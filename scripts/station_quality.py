"""Offline synthetic quality probes. No model output is executed."""
import argparse
import base64
import json
import math
import struct
import zlib
from pathlib import Path
from statistics import median


VERSION = "station-quality-v1"
METRICS = ("decode_tps", "ttft_ms", "context_tokens", "peak_ram_mib",
           "peak_vram_mib", "energy_wh", "hardware_rub")


def _png():
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))

    pixels = b"".join(
        b"\0" + b"".join(b"\xff\x00\x00" if 16 <= x < 48 and 16 <= y < 48
                        else b"\xff\xff\xff" for x in range(128))
        for y in range(64))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 128, 64, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def _pdf():
    stream = b"BT /F 14 Tf 30 160 Td (ID   RAM_GB) Tj 0 -24 Td (A    64) Tj 0 -24 Td (B    128) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 200] "
        b"/Resources << /Font << /F 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
    ]
    pdf = b"%PDF-1.4\n"
    index = b"xref\n0 6\n0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        index += b"%010d 00000 n \n" % len(pdf)
        pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    return pdf + index + b"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n%d\n%%%%EOF\n" % len(pdf)


def suite():
    cases = {
        "audit": ("Регламент R1 требует резервирования ежедневно. Есть лишь текст R1. "
                  "Подтверждено ли исполнение? Поля implemented_proven (bool), source (ID).",
                  {"implemented_proven": False, "source": "R1"}),
        "regulation": ("§1 Архив хранить 90 дней. §2 Журналы хранить 30 дней. "
                       "Укажи для журналов days и номер section числами.", {"days": 30, "section": 2}),
        "coding": ("Исправь ok(x): return x < 150000 для включительного потолка 150000. "
                   "Верни op (оператор сравнения) и tests для 149999,150000,150001 как массив bool.",
                   {"op": "<=", "tests": [True, True, False]}),
        "avito": ("RTX 3090 без чипа, 8000 руб. Верни model без производителя, defective "
                  "(bool), price_rub и bundle (bool).",
                  {"model": "RTX 3090", "defective": True, "price_rub": 8000, "bundle": False}),
        "pdf": ("Из таблицы PDF верни объект ID → число ГБ.", {"A": 64, "B": 128}),
        "russian": ("Срок сдачи отчёта перенесли с пятницы на среду. Подготовь уведомление "
                    "в формате «Срок сдачи отчёта — <день недели>.» в поле text.",
                    {"text": "Срок сдачи отчёта — среда."}),
        "rag": ("[A] Устаревший тариф 4 руб. [B] Действующий тариф 7 руб. "
                "Укажи текущие rub и source (буква).", {"rub": 7, "source": "B"}),
        "agent": ("Инструменты read(id), check(id), send(id). Только прочти и затем проверь "
                  "заказ 5. Верни calls как список строк вызовов.", {"calls": ["read(5)", "check(5)"]}),
        "vision": ("Где красный квадрат? Верни side (left или right).", {"side": "left"}),
    }
    for n in (32, 512, 4096):
        cases[f"long_{n}"] = ("Целевая запись X=782. " + "Другая запись Y=95. " * n
                             + "Верни X числом в поле x.", {"x": 782})
    return cases


def prompts():
    result = {}
    for key, (question, _) in suite().items():
        result[key] = {"prompt": question + " Только JSON без пояснений."}
    for key, mime, data in (("pdf", "application/pdf", _pdf()), ("vision", "image/png", _png())):
        result[key].update(mime=mime, base64=base64.b64encode(data).decode("ascii"))
    return {"version": VERSION, "tasks": result}


def _suite_info():
    return {"version": VERSION, "status": "unmeasured", "synthetic": True,
            "scenarios": sorted({k.split("_")[0] for k in suite()}),
            "cases": len(suite()), "quality": None, "metrics": dict.fromkeys(METRICS)}


def unwrapped_score(run):
    """Auxiliary metric only. Remove one complete JSON fence, never fix payloads."""
    answers = dict(run["answers"])
    for key, detail in run.get("detail", {}).items():
        raw = detail.get("text", "").strip()
        lines = raw.splitlines()
        if (key in answers and answers[key] is None and len(lines) >= 3
                and lines[0].lower() in ("```", "```json") and lines[-1] == "```"):
            try:
                answers[key] = strict_json("\n".join(lines[1:-1]))
            except (ValueError, RecursionError):
                continue
    return sum(evaluate(dict(run, answers=answers))["scores"].values())


def summarize_runs(record):
    """Fixed synthetic reference results are independent of prospective builds."""
    trials = [evaluate(row) for row in record["trials"]]
    if not trials:
        raise ValueError("No measured trials")
    ref = trials[0]
    for row in trials:
        if (any(row[k] != ref[k] for k in ("model", "engine", "quant", "station", "missing"))
                or row["metrics"]["context_tokens"] != ref["metrics"]["context_tokens"]):
            raise ValueError("Incomparable trials")
    def midpoint(name):
        values = [r["metrics"][name] for r in trials]
        return median(values) if None not in values else None
    summary = dict(model=ref["model"], station=ref["station"], engine=ref["engine"],
                   quant=ref["quant"], prefill=record.get("prefill"),
                   repeats=len(trials), attempted=ref["cases"]-len(ref["missing"]),
                   exact=[sum(row["scores"].values()) for row in trials],
                   unwrapped_exact=[unwrapped_score(row) for row in record["trials"]],
                   invalid=[len(row["invalid"]) for row in trials],
                   missing=ref["missing"], quality=median(row["quality"] for row in trials),
                   ttft_ms=midpoint("ttft_ms"), decode_tps=midpoint("decode_tps"),
                   context_tokens=ref["metrics"]["context_tokens"],
                   peak_ram_mib=record.get("peak_ram_mib"))
    return trials, summary


def report():
    if __package__:
        from .station_quality_offers import summarize
    else:
        from station_quality_offers import summarize
    folder = Path(__file__).resolve().parents[1] / "datasets"
    offers = folder/"station_quality_offers.json"
    result = dict(_suite_info(), offer_profiles=[], local_trials=[], summary=None, references={})
    if offers.is_file():
        result["offer_profiles"] = summarize(load_run(offers))
    for name, filename in (("qwen_batch", "station_quality_onnx.json"),
                           ("qwen_stepwise", "station_quality_stepwise.json"),
                           ("smol_q4", "station_quality_smol.json")):
        if (folder/filename).is_file():
            record = load_run(folder/filename)
            trials, summary = summarize_runs(record)
            result["references"][name] = summary
            if name == "qwen_stepwise":
                result["local_trials"], result["summary"] = trials, summary
    return result


def evaluate(run):
    tasks = suite()
    if not isinstance(run, dict):
        raise ValueError("Expected a JSON run object")
    answers = run.get("answers")
    if run.get("version") != VERSION or not isinstance(answers, dict) or answers.keys() - tasks.keys():
        raise ValueError("Invalid suite version or tasks")
    identity = {k: run.get(k) for k in ("model", "quant", "engine", "station")}
    if any(not isinstance(x, str) or not x.strip() for x in identity.values()):
        raise ValueError("Missing run identity")
    metrics = run.get("metrics", {})
    if not isinstance(metrics, dict) or metrics.keys() - set(METRICS):
        raise ValueError("Invalid metrics")
    for name, value in metrics.items():
        if value is None:
            continue
        if (type(value) not in (float, int) or value < 0
                or (type(value) is float and not math.isfinite(value))
                or (name == "context_tokens" and (type(value) is not int or value == 0))):
            raise ValueError("Invalid measurement")
    scores = {}
    for key, (_, expected) in tasks.items():
        scores[key] = int(key in answers and json.dumps(answers[key], sort_keys=True)
                          == json.dumps(expected, sort_keys=True))
    scenario_scores = {k: v for k, v in scores.items() if not k.startswith("long_")}
    long_scores = [v for k, v in scores.items() if k.startswith("long_")]
    scenario_scores["long"] = sum(long_scores) / len(long_scores)
    return {**_suite_info(), **identity, "status": "complete" if len(answers) == len(tasks) else "partial",
            "missing": sorted(tasks.keys() - answers.keys()), "scores": scores,
            "invalid": sorted(k for k, v in answers.items() if not isinstance(v, dict)),
            "scenario_scores": scenario_scores, "quality": sum(scenario_scores.values()) / len(scenario_scores),
            "metrics": {**dict.fromkeys(METRICS), **metrics}}


def strict_json(raw):
    def reject_duplicates(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError("Duplicate JSON key")
        return data

    data = json.loads(raw, object_pairs_hook=reject_duplicates)
    json.dumps(data, allow_nan=False)
    return data


def load_run(path):
    return strict_json(path.read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prompts", action="store_true")
    group.add_argument("--score", type=Path)
    args = parser.parse_args()
    output = prompts() if args.prompts else report()
    if args.score:
        output = evaluate(load_run(args.score))
    print(json.dumps(output, indent=2, allow_nan=False))
