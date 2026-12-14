"""Exact token-ID synthetic retrieval waves on a prestarted trusted llama.cpp server.
No installs, server starts, hardware changes, or automatic publication.
"""
import argparse
import hashlib
import http.client
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import lab_v2
import hardware_inventory as hw
from model_requirements import inspect,digest

def exact_tokens(tokenizer,target,nonce):
    # Separately tokenize complete semantic segments; pad only with repeated distractor tokens.
    start=tokenizer(f"Эксперимент {nonce}.\n",True)
    filler=tokenizer("\nПлановое обслуживание. Подтверждения восстановления нет.\n",False)
    e1=tokenizer("\nE017: отчет подтверждает успешное восстановление системы А.\n",False)
    e2=tokenizer("\nE093: журнал подтверждает успешное восстановление системы Б.\n",False)
    end=tokenizer("\nНазовите все идентификаторы свидетельств успешного восстановления. Только JSON-массив строк.\nОтвет:",False)
    remaining=target-sum(map(len,(start,e1,e2,end)))
    if remaining<0 or not filler or not e1 or not e2 or not end:raise ValueError("target too small")
    def pad(n):return (filler*((n+len(filler)-1)//len(filler)))[:n]
    first=remaining//5;middle=3*remaining//5
    ids=start+pad(first)+e1+pad(middle)+e2+pad(remaining-first-middle)+end
    if len(ids)!=target:raise AssertionError("target mismatch")
    return ids,{"e1_start":len(start)+first,"e2_start":len(start)+first+len(e1)+middle}

def run(port,model,engine,manifest,config_hash,target,window,repeats,concurrency=1,allow_large=False,interval=2):
    if not 256<=target<=1048576 or not target+128<=window<=2097152 or not 1<=repeats<=5 or not 1<=concurrency<=4 or not 1<=interval<=60:
        raise ValueError("limits or output reservation")
    if (target>32768 or concurrency>1 or window>65536) and not allow_large:
        raise ValueError("explicit --allow-large after circuit and memory review")
    inv=hw.inventory()
    waves=[]
    for i in range(repeats):
        inputs=[exact_tokens(lambda s,b:lab_v2.tokenize(port,s,b),target,f"{i}-{j}") for j in range(concurrency)]
        for reuse in (False,True):
            samples=[]
            telemetry_errors=[]
            stop=threading.Event()
            def monitor():
                while not stop.is_set():
                    try:
                        s=hw.sample()
                        s["unix_s"]=time.time()
                        samples.append(s)
                    except (OSError,ValueError,TypeError) as e:
                        telemetry_errors.append(type(e).__name__)
                        break
                    if len(samples)>=3600:break
                    stop.wait(interval)
            worker=threading.Thread(target=monitor)
            worker.start()
            start=time.time()
            begin=time.monotonic()
            def one(item):
                ids,positions=item
                base={"token_ids_sha256":hashlib.sha256(json.dumps(ids,separators=(",",":")).encode()).hexdigest(),
                      "target_prompt_tokens":target,"evidence_positions":positions,"request_start_unix_s":time.time()}
                try:
                    row=lab_v2.adapter("llama.cpp",port,model,"",window,reuse=reuse,pretokenized=ids)
                    return {**base,**row,"status":"complete","request_end_unix_s":time.time()}
                except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException) as e:
                    return {**base,"status":"failed","success":False,"error_type":type(e).__name__,"request_end_unix_s":time.time()}
            try:
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    rows=list(pool.map(one,inputs))
            finally:
                end=time.time()
                elapsed=time.monotonic()-begin
                stop.set()
                worker.join()
            known=all(type(r.get("completion_tokens")) is int and r["completion_tokens"]>=0 for r in rows)
            waves.append({"repeat":i,"cache_mode_requested":"repeat" if reuse else "fresh","concurrency_requested":concurrency,
                          "request_start_unix_s":start,"request_end_unix_s":end,"total_s":elapsed,"rows":rows,
                          "aggregate_client_tps":sum(r["completion_tokens"] for r in rows)/elapsed if known and elapsed>0 else None,
                          "successes":sum(r["success"] for r in rows),"telemetry":samples,"telemetry_errors":telemetry_errors,
                          "ac_energy":None,"energy_attribution":"wave_only_do_not_sum_overlapping_requests"})
    return {"schema":3,"kind":"exact_token_id_synthetic_retrieval","backend":"llama.cpp",
            "model_declared":model,"engine_declared":engine,"artifact_manifest":manifest,"config_sha256":config_hash,
            "runtime_artifact_binding":"not_verified","inventory":inv,"window_tokens_declared":window,
            "waves":waves,"ranking_eligible":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8080)
    p.add_argument("--model",required=True)
    p.add_argument("--engine",required=True)
    p.add_argument("--artifact",type=Path,nargs="+",required=True)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--target",type=int,default=4096)
    p.add_argument("--window",type=int,default=8192)
    p.add_argument("--repeats",type=int,default=3)
    p.add_argument("--concurrency",type=int,default=1)
    p.add_argument("--interval",type=int,default=2)
    p.add_argument("--allow-large",action="store_true")
    p.add_argument("--out",type=Path,default=Path("out/lab-v3.json"))
    a=p.parse_args()
    result=run(a.port,a.model,a.engine,inspect(a.artifact),digest(a.config)["sha256"],a.target,a.window,a.repeats,a.concurrency,a.allow_large,a.interval)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    raise SystemExit(0 if all(w["successes"]==len(w["rows"]) for w in result["waves"]) else 1)
