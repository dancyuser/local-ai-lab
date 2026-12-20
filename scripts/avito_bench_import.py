"""Reviewable numeric extracts. Uses public GitHub data via gh, no upstream code."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import json

OUTPUT = Path(__file__).resolve().parents[1] / "benchmarks/affordable/measurements.jsonl"
DISCUSSION = "https://github.com/ggml-org/llama.cpp/discussions/15013"
ADA = ("zefstones/gpu-inference-lab", "ef1984433b56b0893a63ecbfa6f827c9ea97ecc8", "BENCHMARKS.md")
BLACKWELL = ("castlen3/llama.cpp-gpu-tuning-guide", "b15d0d873ec4fcd9e951a07bf02ba9688aa67263",
             "examples/rtx5060ti-qwen27b.md")
CARDS = {"RTX 3060": 12, "RTX 3090": 24, "RTX 5060 Ti": 16, "RTX A4000": 16,
         "RTX A4500": 20, "RTX A5000": 24, "RTX 3080": 10, "RTX 4070 Ti SUPER": 16}


def gh(*args):
    raw = subprocess.check_output(["gh", "api", *args], timeout=60)
    return raw.decode("utf-8").replace("\r\n", "\n").strip()


def fetch():
    body = gh("graphql", "-f", 'query=query{repository(owner:"ggml-org",name:"llama.cpp"){'
              'discussion(number:15013){body}}}', "--jq", ".data.repository.discussion.body")
    yield body
    for repo, ref, path in (ADA, BLACKWELL):
        yield gh(f"repos/{repo}/contents/{path}?ref={ref}", "--header",
                 "Accept: application/vnd.github.raw+json")


def entry(source, raw, line, gpu, memory, model, quant, engine, version, task, speed,
          *, prompt=None, prefill=None, **fields):
    digest = hashlib.sha256(raw.strip().encode()).hexdigest()
    if source:
        repo, revision, path = source
        url = f"https://github.com/{repo}/blob/{revision}/{path}#L{line}"
    else:
        repo, revision, path, url = "ggml-org/llama.cpp", digest, "discussions/15013", DISCUSSION
    metric = dict(metric="decode", unit="tok/s", value=speed, workload=task)
    if prefill is not None:
        metric["prefill_tps"] = prefill
    if prompt is not None:
        metric["actual_tokens"] = prompt
    data = dict(format="reviewed-v1", status="reported", evidence_class="B",
                model=model, quant=quant, engine=engine, engine_version=version,
                original_url=url, gpus=[dict(name=gpu, vram_gib=memory)], metrics=[metric], **fields)
    return dict(source="affordable", repository=repo, revision=revision, path=path,
                source_line=line, normalized_sha256=digest, data=data)


def extract(cuda, ada, blackwell):
    records = []
    fa = None
    found = set()
    for line, text in enumerate(cuda.splitlines(), 1):
        if text.startswith("#"):
            fa = {"### CUDA Scoreboard for Llama 2 7B, Q4_0 (no FA)": False,
                  "### CUDA Scoreboard for Llama 2 7B, Q4_0 (with FA)": True}.get(text.strip())
        if fa is None or not text.startswith("|"):
            continue
        parts = [s.strip() for s in text.strip("|").split("|")]
        if parts[0] not in CARDS:
            continue
        name, vram, pp, tg, build, _ = parts
        if not vram.startswith(str(CARDS[name]) + " GB /"):
            continue
        if not re.fullmatch("[a-f0-9]{7,40}", build) or (name, fa) in found:
            raise ValueError("Unreviewed CUDA version or duplicate score")
        found.add((name, fa))
        prefill, pp_dev = map(float, pp.split("±"))
        speed, tg_dev = map(float, tg.split("±"))
        records.append(entry(None, cuda, line, name, CARDS[name], "Llama 2 7B", "Q4_0",
                             "llama.cpp CUDA", build, f"tg128 FA={int(fa)}", speed, prefill=prefill,
                             flash_attention=fa, engine_commit=build, prefill_sd=pp_dev, decode_sd=tg_dev,
                             protocol="llama-bench -ngl 99, pp512 and tg128 measured separately"))
    if found != {(k, flag) for k in CARDS for flag in (True, False)}:
        raise ValueError("Missing CUDA row")
    if not all(s in ada for s in ("RTX 4060 Ti 16 GB", "no second card", "Basalt 0.5.7",
                                  "Qwen4-35B-A3B UD-Q4_K_XL v3", "Ryzen 7 7800X3D / 32 GB")):
        raise ValueError("Unrecognized Ada platform")
    for line, text in enumerate(ada.splitlines(), 1):
        if text.startswith("## 2."):
            break
        row = [s.strip() for s in text.strip("|").split("|")]
        if len(row) != 7 or row[1] not in ("`int8`", "`k8v4`"):
            continue
        ctx, kv, prompt, pp, _, tg, _ = row
        records.append(entry(ADA, ada, line, "RTX 4060 Ti", 16, "Qwen4-35B-A3B", "UD-Q4_K_XL v3",
                             "Basalt-Ada", "0.5.7", "hybrid " + kv.strip("`"), float(tg),
                             prompt=int(prompt.replace(" ", "")), prefill=int(pp.replace(" ", "")),
                             kv=kv.strip("`"), context_tokens=int(ctx.replace(" ", "")),
                             cpu="Ryzen 7 7800X3D", ram_gib=32,
                             engine_commit="f6b27767fd4d04d6336fcb8596477fc5be25007d",
                             protocol="Windows 11, CUDA 13.0, greedy, 1 request, spec=0, VRAM + host RAM"))
    if len(records) != len(found) + 9:
        raise ValueError("Missing Ada rows")
    if not all(s in blackwell for s in ("RTX 5060 Ti 16GB", "Qwen3.6-27B-Q4_K_M.gguf",
                                          "9596 (18ef86ece)", "Xeon E5-2666 v3")):
        raise ValueError("Unrecognized Blackwell platform")
    for line, text in enumerate(blackwell.splitlines(), 1):
        match = re.match(r"^\| ngl=(58|60|61), ctx=24576, q8_0 \| (\d+) \| (\d+\.\d+) \|", text)
        if not match:
            continue
        layers, pp, tg = match.groups()
        records.append(entry(BLACKWELL, blackwell, line, "RTX 5060 Ti", 16, "Qwen3.6-27B", "Q4_K_M",
                             "llama.cpp CUDA", "b9596", f"tg128 ngl={layers}", float(tg),
                             prefill=int(pp), kv="q8_0", context_tokens=24576, cpu="Xeon E5-2666 v3",
                             engine_commit="18ef86ece", protocol="pp512 and tg128, partial GPU offload",
                             notes="OOM reported at 62 layers / 24576 and 61 layers / 32768."))
    if len(records) != len(found) + 12:
        raise ValueError("Missing Blackwell rows")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write a candidate for review instead of checking the snapshot")
    args = parser.parse_args()
    rows = extract(*fetch())
    payload = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_bytes(payload.encode())
    elif OUTPUT.read_text(encoding="utf8") != payload:
        raise SystemExit("Upstream changed. Review a new --output file manually.")
    print(f"{len(rows)} rows")
