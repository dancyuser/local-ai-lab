"""Optional read-only upstream gguf.GGUFReader adapter; no custom binary parser.
Requires a locally installed and reviewed gguf package, no automatic installation.
"""
import argparse
import importlib.metadata
import json
from collections import defaultdict
from pathlib import Path
from model_requirements import digest
PIN="0980447e53de96698b19db261baba9a21d6a3707"

def inspect_gguf(path,reader_factory=None,version=None):
    p=Path(path);before=digest(p)
    if reader_factory is None:
        try:
            from gguf import GGUFReader
            version=importlib.metadata.version("gguf")
        except (ImportError,importlib.metadata.PackageNotFoundError) as e:
            raise ValueError("install/review gguf separately; optional parser unavailable") from e
        reader_factory=GGUFReader
    reader=reader_factory(p,mode="r")
    types=defaultdict(lambda:{"tensor_count":0,"tensor_bytes":0,"stored_elements":0})
    spans=[];names=set()
    for t in reader.tensors:
        name=t.name;n=int(t.n_bytes);elements=int(t.n_elements);offset=int(t.data_offset)
        if name in names or n<0 or elements<0 or offset<0 or offset+n>before["bytes"]:raise ValueError("invalid or duplicate tensor span")
        names.add(name);spans.append((offset,offset+n))
        k=t.tensor_type.name;v=types[k];v["tensor_count"]+=1;v["tensor_bytes"]+=n;v["stored_elements"]+=elements
    previous=0
    for lo,hi in sorted(spans):
        if lo<previous:raise ValueError("overlapping GGUF tensors")
        previous=hi
    def field(name):
        f=reader.get_field(name)
        if f is None:return None
        v=f.contents()
        return v if type(v) in (int,str,bool) else None
    arch=field("general.architecture")
    meta={k:field(k) for k in ("general.architecture","general.file_type","split.no","split.count","split.tensors.count")}
    if isinstance(arch,str) and arch.isascii() and arch.replace("_","").isalnum():
        for k in ("block_count","context_length","embedding_length","attention.head_count","attention.head_count_kv","expert_count","expert_used_count"):
            meta[arch+"."+k]=field(arch+"."+k)
    del reader
    if digest(p)!=before:raise ValueError("artifact changed during inspection")
    return {**before,"format":"gguf","parser_version":version,"reviewed_upstream_commit":PIN,"installed_commit_verified":False,
            "tensor_count":len(names),"tensor_payload_bytes":sum(v["tensor_bytes"] for v in types.values()),
            "stored_tensor_elements":sum(v["stored_elements"] for v in types.values()),"quant_histogram":dict(types),
            "metadata":meta,"logical_parameter_count":None,"resident_bytes":None}
def inspect_set(paths,reader_factory=None,version=None):
    identities=set();rows=[]
    for p in map(Path,paths):
        ident=(p.stat().st_dev,p.stat().st_ino)
        if ident in identities:raise ValueError("duplicate file")
        identities.add(ident);rows.append(inspect_gguf(p,reader_factory,version))
    if not rows:raise ValueError("explicit artifacts required")
    counts={r["metadata"].get("split.count") for r in rows};indices=[r["metadata"].get("split.no") for r in rows]
    count=next(iter(counts)) if len(counts)==1 else None
    split_index_coverage=type(count) is int and count>0 and len(rows)==count and all(type(i) is int for i in indices) and set(indices)==set(range(count))
    return {"files":rows,"artifact_disk_bytes":sum(r["bytes"] for r in rows),"tensor_payload_bytes":sum(r["tensor_payload_bytes"] for r in rows),
            "split_index_coverage":split_index_coverage,"completeness":"not_verified_same_artifact_or_runtime","resident_bytes":None}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--artifact",type=Path,nargs="+",required=True)
    a=p.parse_args();print(json.dumps(inspect_set(a.artifact),indent=2,allow_nan=False))
