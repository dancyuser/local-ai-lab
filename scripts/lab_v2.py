"""Synthetic local retrieval pilot, native llama.cpp and Ollama adapters."""
import argparse
import hashlib
import http.client
import json
import math
import re
import time
from pathlib import Path

GOLD={"E017","E093"}
def corpus(lines,nonce):
    if not 3<=lines<=60000:raise ValueError("lines 3..60000")
    # Gold evidence at separated depths; distractor IDs cannot collide.
    docs=[f"D{i:06d}: плановое обслуживание объекта {i%97}; подтверждения восстановления нет." for i in range(lines)]
    docs.insert(lines//5,"E017: отчет подтверждает успешное восстановление системы А.")
    docs.insert(4*lines//5,"E093: журнал подтверждает успешное восстановление системы Б.")
    return f"Эксперимент {nonce}.\n"+"\n".join(docs)+"\nНазовите все идентификаторы свидетельств успешного восстановления. Только JSON-массив строк, без пояснений.\nОтвет:"

def assess(answer):
    try:
        obj=json.loads(answer.strip())
        if not isinstance(obj,list) or any(not isinstance(x,str) for x in obj) or len(set(obj))!=len(obj):
            raise ValueError("not unique string array")
        got=set(obj)
    except (ValueError,TypeError):
        return {"format_ok":False,"recall":0.0,"precision":0.0,"invented_or_wrong":None,"success":False}
    hit=len(got&GOLD)
    return {"format_ok":True,"recall":hit/len(GOLD),"precision":hit/len(got) if got else 0.0,
            "invented_or_wrong":len(got-GOLD),"success":got==GOLD}

def post(port,path,body):
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=180)
    try:
        conn.request("POST",path,json.dumps(body).encode(),{"Content-Type":"application/json"})
        resp=conn.getresponse()
        if resp.status!=200:raise ValueError("HTTP "+str(resp.status))
        return conn,resp
    except BaseException:
        conn.close()
        raise

def tokenize(port,prompt,add_special=True):
    c,r=post(port,"/tokenize",{"content":prompt,"add_special":add_special,"parse_special":False})
    try:
        ids=json.loads(r.read())["tokens"]
        if not isinstance(ids,list) or any(type(x) is not int or x<0 for x in ids):raise ValueError("bad tokenizer result")
        return ids
    finally:c.close()

def rate(n,d,scale=1):
    if type(n) not in (int,float) or type(d) not in (int,float) or not math.isfinite(n) or not math.isfinite(d) or n<0 or d<=0:return None
    return n/d*scale

def adapter(backend,port,model,prompt,window,max_tokens=128,reuse=False,pretokenized=None):
    if backend not in ("llama.cpp","ollama"):raise ValueError("backend")
    if window<=max_tokens:raise ValueError("window too small")
    if pretokenized is not None and backend!="llama.cpp":raise ValueError("token IDs require llama.cpp")
    ids=(pretokenized if pretokenized is not None else tokenize(port,prompt)) if backend=="llama.cpp" else None
    if ids is not None and (not ids or any(type(x) is not int or x<0 for x in ids)):
        raise ValueError("invalid prompt token IDs")
    if ids is not None and len(ids)+max_tokens>window:raise ValueError("tokenized prompt exceeds declared window")
    if ids is None and len(prompt.encode())>window-max_tokens:
        raise ValueError("Ollama conservative byte guard; tokenizer unavailable")
    if backend=="llama.cpp":
        path="/completion"
        body={"prompt":ids,"n_predict":max_tokens,"temperature":0,"stream":True,"cache_prompt":reuse}
    else:
        path="/api/generate"
        body={"model":model,"prompt":prompt,"raw":True,"stream":True,
              "options":{"temperature":0,"num_predict":max_tokens,"num_ctx":window}}
    start=time.monotonic()
    c,r=post(port,path,body)
    answer=[]
    first=None
    final=None
    try:
        for line in r:
            line=line.strip()
            if not line:continue
            if backend=="llama.cpp":
                if not line.startswith(b"data:"):continue
                line=line[5:].strip()
                if line==b"[DONE]":break
            obj=json.loads(line)
            if obj.get("error"):raise ValueError("runtime error")
            content=obj.get("content" if backend=="llama.cpp" else "response") or ""
            if content or obj.get("thinking") or obj.get("reasoning_content"):
                if first is None:first=time.monotonic()
            if content:answer.append(content)
            if obj.get("stop" if backend=="llama.cpp" else "done"):
                final=obj
                break
    finally:c.close()
    elapsed=time.monotonic()-start
    if final is None:raise ValueError("incomplete stream")
    if backend=="llama.cpp":
        t=final.get("timings") or {}
        actual=final.get("tokens_evaluated")
        cached=final.get("tokens_cached")
        # tokens_cached is server-reported reusable count, not guaranteed per-request cache hit.
        evaluated=t.get("prompt_n")
        prompt_rate=rate(evaluated,t.get("prompt_ms"),1000)
        decode=rate(t.get("predicted_n"),t.get("predicted_ms"),1000)
        out_tokens=t.get("predicted_n")
        complete=final.get("stop_type") in ("eos","word")
        context_ok=actual==len(ids) and final.get("truncated") is False
        trunc=final.get("truncated")
    else:
        actual=final.get("prompt_eval_count")
        cached=final.get("prompt_eval_cached_count")
        evaluated=actual-cached if type(actual) is int and type(cached) is int and 0<=cached<=actual else None
        prompt_rate=rate(evaluated,final.get("prompt_eval_duration"),10**9)
        out_tokens=final.get("eval_count")
        decode=rate(out_tokens,final.get("eval_duration"),10**9)
        complete=final.get("done_reason")=="stop"
        context_ok=None
        trunc=None
    score=assess("".join(answer))
    score["success"]=score["success"] and complete and context_ok is not False
    return {"actual_prompt_tokens_reported":actual,"tokenizer_count":len(ids) if ids is not None else None,
            "context_count_matches_no_truncation":context_ok,"truncated":trunc,"cached_tokens_reported":cached,
            "native_fresh_prompt_tokens":evaluated,"completion_tokens":out_tokens,
            "native_prefill_tps":prompt_rate,"native_decode_tps":decode,
            "ttft_s":None if first is None else first-start,"total_s":elapsed,
            "normal_finish":complete,"wall_joules":None,**score}

def run(backend,port,model,engine,artifact_sha,config_sha,lines,window,repeats,allow_large=False):
    if not 1<=repeats<=5 or not 256<=window<=1048576 or not 3<=lines<=60000:raise ValueError("range")
    if (window>32768 or lines>1000) and not allow_large:raise ValueError("explicit --allow-large required after circuit/memory review")
    for h in (artifact_sha,config_sha):
        if not re.fullmatch("[0-9a-f]{64}",h):raise ValueError("require declared SHA256")
    rows=[]
    for i in range(repeats):
        prompt=corpus(lines,i)
        for mode in ("fresh_requested","repeat_requested"):
            base={"repeat":i,"cache_mode_requested":mode,"prompt_sha256":hashlib.sha256(prompt.encode()).hexdigest(),
                  "request_start_unix_s":time.time()}
            try:
                row=adapter(backend,port,model,prompt,window,reuse=mode=="repeat_requested")
                rows.append({**base,"request_end_unix_s":time.time(),"status":"complete",**row})
            except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException) as e:
                rows.append({**base,"request_end_unix_s":time.time(),"status":"failed","error_type":type(e).__name__,"success":False})
    return {"schema":2,"kind":"synthetic_retrieval_pilot_raw_prompt","backend":backend,"model_declared":model,
            "engine_declared":engine,"artifact_sha256_declared":artifact_sha,"config_sha256_declared":config_sha,
            "window_tokens_declared":window,"distractor_lines":lines,"rows":rows,
            "attempts":len(rows),"successes":sum(x["success"] for x in rows),"ranking_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backend",choices=["llama.cpp","ollama"],required=True)
    p.add_argument("--port",type=int)
    p.add_argument("--model",required=True)
    p.add_argument("--engine",required=True)
    p.add_argument("--artifact-sha256",required=True)
    p.add_argument("--config-sha256",required=True)
    p.add_argument("--lines",type=int,default=50)
    p.add_argument("--window",type=int,default=8192)
    p.add_argument("--repeats",type=int,default=3)
    p.add_argument("--allow-large",action="store_true")
    p.add_argument("--out",type=Path,default=Path("out/lab-v2.json"))
    a=p.parse_args()
    result=run(a.backend,a.port or (8080 if a.backend=="llama.cpp" else 11434),a.model,a.engine,a.artifact_sha256,a.config_sha256,a.lines,a.window,a.repeats,a.allow_large)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({"attempts":result["attempts"],"successes":result["successes"]}))
    raise SystemExit(0 if result["successes"]==result["attempts"] else 1)
