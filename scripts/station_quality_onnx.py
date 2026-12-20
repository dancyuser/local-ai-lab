"""Run synthetic station probes on a pinned, small, CPU-only ONNX model offline."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter

if __package__:
    from . import station_quality as quality
else:
    import station_quality as quality

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "private/station-quality/qwen"
REVISION = "22942cb7d7ba4cc81bb4673549ca4d4614469b5e"
MODEL = "onnx-community/Qwen2.5-0.5B-Instruct"
FILES = {
    "model_int8.onnx": "41834041ab1b29eff9fc592f1a29a1844133aea35832ea9fa91682be13016100",
    "tokenizer.json": "a8506e7111b80c6d8635951a02eab0f4e1a8e4e5772da83846579e97b16f61bf",
}
CONTEXT = 512
LIMIT = 72
REPEATS = 3
SMOL_DIR = DIRECTORY.parent / "smol"
SMOL_MODEL = "HuggingFaceTB/SmolLM2-135M-Instruct"
SMOL_REVISION = "12fd25f77366fa6b3b4b768ec3050bf629380bac"
SMOL_FILES = {
    "model_q4.onnx": "933577110303a2964096d19b6f15d3b4639bef7f99481ac0b61d9f3ad72f392a",
    "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
}


def check_files(folder, files=FILES):
    for name, expected in files.items():
        checksum = hashlib.sha256()
        with (folder/name).open("rb") as source:
            for block in iter(lambda: source.read(1024**2), b""):
                checksum.update(block)
        if checksum.hexdigest() != expected:
            raise ValueError("Unexpected file checksum: " + name)


def parse_answer(raw):
    try:
        candidate = quality.strict_json(raw)
        return candidate if isinstance(candidate, dict) else None
    except (ValueError, RecursionError):
        return None


def text_input(task):
    return ("<|im_start|>system\nYou are a helpful assistant. Return only a JSON object.<|im_end|>\n"
            "<|im_start|>user\n" + task["prompt"] + "<|im_end|>\n<|im_start|>assistant\n")


def generate(session, tokenizer, task, np, *, stepwise=False, smol=False):
    """Cache is per task. Measure from tokenization to first token and subsequent decode."""
    if "mime" in task:
        return {"skip": "modality"}
    started = perf_counter()
    ids = tokenizer.encode(text_input(task)).ids
    count = len(ids)
    if count + LIMIT > CONTEXT:
        return {"skip": "context", "input_tokens": count}
    layers, heads, stop = (30, 3, (2,)) if smol else (24, 2, (151643, 151645))
    past = {f"past_key_values.{i}.{part}": np.empty((1, heads, 0, 64), np.float32)
            for i in range(layers) for part in ("key", "value")}
    names = ["logits"] + [name.replace("past_key_values", "present") for name in past]
    decoded = []
    pos = 0
    first = last = None
    def step(tokens, offset):
        feed = dict(past, input_ids=np.array([tokens], np.int64),
                    attention_mask=np.ones((1, offset+len(tokens)), np.int64),
                    position_ids=np.arange(offset, offset+len(tokens), dtype=np.int64)[None, :])
        logits, *cache = session.run(names, feed)
        past.update(zip(past, cache, strict=True))
        return int(logits[0,-1].argmax())

    if stepwise:
        for i, token_id in enumerate(ids[:-1]):
            step([token_id], i)
        pos = len(ids)-1
        ids = ids[-1:]
    for _ in range(LIMIT):
        token = step(ids, pos)
        if token in stop:
            break
        last = perf_counter()
        if first is None:
            first = last
        decoded.append(token)
        pos += len(ids)
        ids = [token]
    raw = tokenizer.decode(decoded, skip_special_tokens=False)
    return {"text": raw, "answer": parse_answer(raw), "input_tokens": count,
            "generated_tokens": len(decoded), "truncated": len(decoded) == LIMIT,
            "ttft_ms": round(1000*(first-started), 2) if first is not None else None,
            "decode_tps": round((len(decoded)-1)/(last-first), 2) if len(decoded)>1 and last>first else None}


def trial(session, tokenizer, tasks, np, engine, stepwise, smol=False):
    detail = {key: generate(session, tokenizer, task, np, stepwise=stepwise, smol=smol)
              for key, task in tasks.items()}
    answers = {key: row["answer"] for key, row in detail.items() if "skip" not in row}
    metrics = {"context_tokens": CONTEXT}
    for name in ("ttft_ms","decode_tps"):
        values = [row[name] for row in detail.values() if row.get(name) is not None]
        metrics[name] = round(median(values), 2) if values else None
    return dict(version=quality.VERSION, model=SMOL_MODEL if smol else MODEL, quant="q4" if smol else "int8", engine=engine,
                station="local-cpu-1t", answers=answers, metrics=metrics, detail=detail)


def run(stepwise=True, smol=False):
    import psutil
    if psutil.virtual_memory().available < 2600*1024**2:
        raise MemoryError("Insufficient free RAM for a concurrent local test")
    folder, files = (SMOL_DIR, SMOL_FILES) if smol else (DIRECTORY, FILES)
    check_files(folder, files)
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(folder/"tokenizer.json"))
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = options.enable_mem_pattern = False
    if not stepwise and not smol:
        options.add_session_config_entry("session.disable_prepacking", "1")
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    weights = folder / ("model_q4.onnx" if smol else "model_int8.onnx")
    session = ort.InferenceSession(str(weights), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    control = {"prompt": "What is the capital of France? Answer with one word."}
    chunk_control = {key: generate(session, tokenizer, control, np, stepwise=flag, smol=smol)
                     for key, flag in (("batch", False), ("stepwise", True))} if stepwise or smol else {}
    print("Control", chunk_control, flush=True)
    tasks = quality.prompts()["tasks"]
    trials = []
    for i in range(REPEATS):
        record = trial(session, tokenizer, tasks, np, "onnxruntime-" + ort.__version__, stepwise, smol)
        trials.append(record)
        partial = folder / ("stepwise-progress.json" if stepwise else "batch-progress.json")
        partial.write_text(json.dumps(trials, indent=2, ensure_ascii=False), encoding="utf-8")
        print(i+1, quality.evaluate(record)["scores"], record["metrics"], flush=True)
    info = psutil.Process().memory_info()
    peak = getattr(info, "peak_wset", None)
    return dict(prefill="stepwise" if stepwise else "batch", control=chunk_control,
                revision=SMOL_REVISION if smol else REVISION, hashes=files, tokens_limit=LIMIT, threads=1,
                decoding="greedy", peak_ram_mib=round(peak/1024**2, 2) if peak else None,
                trials=trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy-batch", action="store_true")
    mode.add_argument("--smol", action="store_true")
    args = parser.parse_args()
    data = run(stepwise=not args.legacy_batch and not args.smol, smol=args.smol)
    print("peak_ram_mib", data["peak_ram_mib"])
    path = DIRECTORY / ("runs.json" if args.legacy_batch else "stepwise.json")
    if args.smol:
        path = SMOL_DIR / "runs.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")
