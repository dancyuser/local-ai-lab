"""Inspect explicitly selected local model files. No downloads, code loading or inference."""
import argparse
import hashlib
import json
import math
import stat
from pathlib import Path
from memory_feasibility import evaluate,GIB

def digest(path):
    p=Path(path)
    before=p.stat()
    if not stat.S_ISREG(before.st_mode):raise ValueError("regular files only")
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b""):h.update(chunk)
    after=p.stat()
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
        raise ValueError("file changed during hashing")
    return {"bytes":before.st_size,"sha256":h.hexdigest()}

def no_duplicates(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate JSON key")
        d[k]=v
    return d

def safetensor_header(path):
    p=Path(path)
    with p.open("rb") as f:
        n=int.from_bytes(f.read(8),"little")
        if not 2<=n<=100_000_000 or n>p.stat().st_size-8:raise ValueError("invalid header size")
        header=json.loads(f.read(n),object_pairs_hook=no_duplicates)
    if not isinstance(header,dict):raise ValueError("invalid header")
    payload=p.stat().st_size-8-n
    spans=[]
    elements=0
    for name,v in header.items():
        if name=="__metadata__":continue
        shape=v["shape"];lo,hi=v["data_offsets"]
        if not isinstance(shape,list) or any(type(x) is not int or x<0 for x in shape):
            raise ValueError("invalid shape")
        if type(lo) is not int or type(hi) is not int or not 0<=lo<=hi<=payload:
            raise ValueError("invalid tensor offsets")
        spans.append((lo,hi))
        elements+=math.prod(shape)
    end=0
    for lo,hi in sorted(spans):
        if lo!=end:raise ValueError("gap or overlap")
        end=hi
    if end!=payload:raise ValueError("unindexed payload")
    return {"tensor_payload_bytes":payload,"stored_tensor_elements":elements,"tensor_count":len(spans)}
    
def inspect(files):
    if not files:raise ValueError("explicit artifact files required")
    identities=set();rows=[]
    for path in map(Path,files):
        identity=(path.stat().st_dev,path.stat().st_ino)
        if identity in identities:raise ValueError("same file supplied twice")
        identities.add(identity)
        row=digest(path)
        if path.suffix.lower()==".safetensors":
            row.update(format="safetensors",**safetensor_header(path))
            if digest(path)!= {k:row[k] for k in ("bytes","sha256")}:raise ValueError("artifact changed during inspection")
        elif path.suffix.lower()==".gguf":
            with path.open("rb") as f:
                if f.read(4)!=b"GGUF":raise ValueError("invalid GGUF magic")
            row.update(format="gguf",tensor_payload_bytes=None,stored_tensor_elements=None)
        else:raise ValueError("select only GGUF or safetensors files")
        rows.append(row)
    rows.sort(key=lambda x:x["sha256"])
    manifest_sha=hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"files":rows,"manifest_sha256":manifest_sha,"artifact_disk_bytes":sum(x["bytes"] for x in rows),
            "tensor_payload_bytes":sum(x["tensor_payload_bytes"] for x in rows) if all(x["tensor_payload_bytes"] is not None for x in rows) else None,
            "completeness":"operator_selected_not_verified_against_index",
            "resident_bytes":None,"logical_parameter_count":None}

def kv_bytes(config,context,streams,dtype,standard_full_attention=False):
    # Explicit opt-in only; hybrid/MLA/sliding/recurrent or model-specific cache geometry must be separate.
    if any(type(x) is not int or x<=0 for x in (context,streams)):raise ValueError("positive context/streams")
    if dtype not in ("fp16","bf16","fp32","int8_raw"):raise ValueError("unknown KV dtype")
    if not standard_full_attention:return None
    forbidden=("sliding_window","layer_types","attention_chunk_size","kv_lora_rank","q_lora_rank",
               "linear_attn_config","mamba_d_state","num_hidden_layers_override")
    if any(config.get(k) not in (None,False,0,[]) for k in forbidden):return None
    if config.get("is_encoder_decoder") or config.get("text_config") is not None:return None
    limit=config.get("max_position_embeddings")
    if type(limit) is int and context>limit:return None
    layers=config.get("num_hidden_layers")
    heads=config.get("num_attention_heads")
    kv=config.get("num_key_value_heads",heads)
    dim=config.get("head_dim")
    if dim is None:
        hidden=config.get("hidden_size")
        if type(hidden) is not int or type(heads) is not int or heads<=0 or hidden%heads:return None
        dim=hidden//heads
    if any(type(x) is not int or x<=0 for x in (layers,heads,kv,dim)) or heads%kv:return None
    return 2*layers*kv*dim*context*streams*{"fp16":2,"bf16":2,"fp32":4,"int8_raw":1}[dtype]

def placements(weight_bytes,kv,context,gpu_gib,ram_gib,extra_host_bytes=None,reserve_per_gpu=None):
    # Byte-divisible screening, not actual layer packing, tensor parallelism or proof of offload support.
    if not gpu_gib or any(type(x) is not int or x<=0 for x in gpu_gib+[ram_gib]):
        raise ValueError("positive pool sizes")
    pools={f"gpu{i}":x*GIB for i,x in enumerate(gpu_gib)}
    pools["host"]=ram_gib*GIB
    def comp(name,size,placement=None):
        return {"name":name,"bytes":size,"placement_bytes":placement}
    def scenario(label,weight_placement,kv_placement):
        reserve=None if reserve_per_gpu is None else {k:reserve_per_gpu for k in pools if k!="host"}
        rows=[comp("weights",weight_bytes,weight_placement),comp("kv",kv,kv_placement),
              comp("external_table",extra_host_bytes,None if extra_host_bytes is None else {"host":extra_host_bytes}),
              comp("draft",None),comp("architecture_state",None),comp("runtime_buffers",None),
              comp("reserve",None if reserve is None else sum(reserve.values()),reserve)]
        s={"pools_bytes":pools,"context_tokens":context,"components":rows}
        return {"id":label,"scenario":s,"result":evaluate(s)}
    result=[scenario("single_gpu",{"gpu0":weight_bytes},None if kv is None else {"gpu0":kv}),
            scenario("host_only",{"host":weight_bytes},None if kv is None else {"host":kv})]
    for target in ("gpu0","host"):
        left=weight_bytes
        w={}
        for k,cap in pools.items():
            if k=="host":continue
            available=max(0,cap-(reserve_per_gpu or 0)-(kv or 0 if target==k else 0))
            w[k]=min(left,available)
            left-=w[k]
        w["host"]=left
        result.append(scenario("byte_split_kv_"+target,w,None if kv is None else {target:kv}))
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifact",type=Path,nargs="+",required=True)
    p.add_argument("--config",type=Path)
    p.add_argument("--context",type=int,default=32768)
    p.add_argument("--streams",type=int,default=1)
    p.add_argument("--kv",choices=["fp16","bf16","fp32","int8_raw"],default="fp16")
    p.add_argument("--standard-full-attention",action="store_true")
    p.add_argument("--gpu-gib",type=int,nargs="+",default=[12])
    p.add_argument("--ram-gib",type=int,default=64)
    p.add_argument("--assume-disk-bytes-as-weights",action="store_true")
    a=p.parse_args()
    m=inspect(a.artifact)
    config=json.loads(a.config.read_text(encoding="utf-8")) if a.config else {}
    k=kv_bytes(config,a.context,a.streams,a.kv,a.standard_full_attention)
    out={"manifest":m,"config_sha256":digest(a.config)["sha256"] if a.config else None,"kv_payload_bytes":k,
         "context_tokens_per_stream":a.context,"streams":a.streams,"kv_format":a.kv,"scenarios":[],
         "note":"Raw KV payload only; int8 excludes quantization metadata. No architecture inference for hybrid models. Disk bytes as resident weights is a hypothetical assumption, not a bound."}
    if a.assume_disk_bytes_as_weights:
        out["scenarios"]=placements(m["artifact_disk_bytes"],k,a.context,a.gpu_gib,a.ram_gib)
    print(json.dumps(out,indent=2,allow_nan=False))
