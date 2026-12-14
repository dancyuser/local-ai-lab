"""Local-only synthetic audit pilot. No model installs or hardware stress."""
import argparse
import hashlib
import http.client
import json
import time
from pathlib import Path

TASKS = [
    ("missing-proof", "Документ A: резервная копия создается ежедневно. Свидетельства восстановления отсутствуют. Подтверждено ли восстановление? Ответьте одним словом: ДА или НЕТ.", "НЕТ"),
    ("version", "Документ A от 01.01.2025: срок 30 дней. Документ B от 01.01.2026 заменяет A: срок 90 дней. Укажите только действующий срок числом.", "90"),
    ("reference", "Свидетельство E01: журнал входа. E02: отчет о проверке восстановления. Какой идентификатор подтверждает проверку восстановления? Ответьте только идентификатором.", "E02"),
    ("negative", "В документах E01 и E02 нет сведений о шифровании. Укажите только: ПОДТВЕРЖДЕНО или НЕИЗВЕСТНО.", "НЕИЗВЕСТНО"),
]

def score(answer, expected):
    return answer.strip().rstrip(".").casefold() == expected.casefold()

def request(port, model, prompt, max_tokens=128, timeout=120):
    # Literal loopback, no proxy or redirect following; never send credentials.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True}}
    start = time.monotonic()
    first = last = None
    usage = {}
    chunks = []
    reason = None
    done = False
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError("HTTP " + str(resp.status))
        for line in resp:
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                done = True
                break
            obj = json.loads(data)
            if obj.get("error"):
                raise ValueError("runtime error")
            if obj.get("usage"):
                usage = obj["usage"]
            for choice in obj.get("choices", []):
                delta = choice.get("delta", {})
                content = delta.get("content") or ""
                reasoning = delta.get("reasoning_content") or ""
                if content or reasoning:
                    last = time.monotonic()
                    if first is None:
                        first = last
                if content:
                    chunks.append(content)
                if choice.get("finish_reason"):
                    reason = choice["finish_reason"]
        if not done or reason is None:
            raise ValueError("incomplete SSE")
        elapsed = time.monotonic()-start
        return {"answer": "".join(chunks), "finish": reason,
                "actual_prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "ttft_s": None if first is None else first-start,
                "total_s": elapsed,
                "client_completion_tps": None if not usage.get("completion_tokens") else usage["completion_tokens"]/elapsed,
                "native_decode_tps": None, "native_prefill_tps": None, "wall_joules": None}
    finally:
        conn.close()

def run(port, model, artifact_sha256, engine, config_sha256, repeats=3):
    if not 1 <= repeats <= 10:
        raise ValueError("repeats must be 1..10")
    for digest in (artifact_sha256, config_sha256):
        if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("require lowercase SHA-256")
    rows = []
    for repeat in range(repeats):
        for task, prompt, expected in TASKS:
            # Different nonce is not proof of cache miss. Server usage is authoritative if provided.
            prompt = "Тест " + str(repeat) + ": " + prompt
            base = {"task": task, "repeat": repeat, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
            try:
                result = request(port, model, prompt)
                answer = result.pop("answer")
                rows.append({**base, **result, "status": "complete",
                             "success": result["finish"]=="stop" and score(answer, expected)})
            except (OSError, ValueError, http.client.HTTPException) as e:
                rows.append({**base, "status": "failed", "error_type": type(e).__name__, "success": False})
    return {"schema": 1, "kind": "local_synthetic_smoke", "model": model,
            "artifact_sha256_declared": artifact_sha256, "engine_build_declared": engine,
            "config_sha256_declared": config_sha256, "repeats": repeats, "rows": rows,
            "successes": sum(x["success"] for x in rows), "attempts": len(rows),
            "ranking_eligible": False, "physical_power_measured": False}

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--model", required=True)
    p.add_argument("--artifact-sha256", required=True)
    p.add_argument("--engine", required=True)
    p.add_argument("--config-sha256", required=True)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--out", type=Path, default=Path("out/lab-smoke.json"))
    a = p.parse_args()
    result = run(a.port,a.model,a.artifact_sha256,a.engine,a.config_sha256,a.repeats)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({"successes":result["successes"],"attempts":result["attempts"]}))
    raise SystemExit(0 if result["successes"]==result["attempts"] else 1)
