"""Read-only local hardware inventory and bounded telemetry; no load generation."""
import argparse
import csv
import json
import math
import os
import platform
import subprocess
import time
from pathlib import Path

GIB=2**30
GPU_FIELDS=("index","name","memory.total","driver_version","pcie.link.gen.current",
            "pcie.link.width.current","pcie.link.gen.max","pcie.link.width.max")
SENSOR_FIELDS=("index","memory.used","utilization.gpu","temperature.gpu","power.draw",
               "power.limit","clocks.sm","clocks.mem","pcie.link.gen.current","pcie.link.width.current")

def command(args):
    try:
        p=subprocess.run(args,capture_output=True,text=True,encoding="utf-8",errors="replace",
                         timeout=8,check=True)
        return p.stdout
    except (OSError,subprocess.SubprocessError):
        return None

def number(value):
    try:
        x=float(value)
        return x if math.isfinite(x) and x>=0 else None
    except (TypeError,ValueError):
        return None

def gpu_query(fields):
    # No UUIDs, serials, PCI bus addresses or process lists.
    raw=command(["nvidia-smi","--query-gpu="+",".join(fields),"--format=csv,noheader,nounits"])
    if raw is None:
        return None
    out=[]
    for row in csv.reader(raw.splitlines(),skipinitialspace=True):
        if len(row)!=len(fields):
            return None
        out.append({k:(v.strip() if k in ("name","driver_version") else number(v))
                    for k,v in zip(fields,row)})
    return out

def linux_memory():
    try:
        data={}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key,_,rest=line.partition(":")
            if key in ("MemTotal","MemAvailable","SwapTotal","SwapFree"):
                data[key]=int(rest.split()[0])*1024
        return data
    except (OSError,ValueError,IndexError):
        return {}

def linux_cpu():
    try:
        rows=Path("/proc/cpuinfo").read_text().splitlines()
        fields={}
        for line in rows:
            key,_,value=line.partition(":")
            if key.strip() in ("model name","flags"):
                fields.setdefault(key.strip(),value.strip())
        flags=set(fields.get("flags","").split())
        return {"model":fields.get("model name"),"avx2":"avx2" in flags if flags else None,
                "avx512f":"avx512f" in flags if flags else None}
    except OSError:
        return {}

def read_value(path):
    try:return path.read_text().strip()
    except OSError:return None

def linux_devices(root=Path("/sys")):
    disks=[]
    for p in sorted((root/"block").glob("*")):
        if not (p/"device").exists():continue
        sectors=number(read_value(p/"size"))
        disks.append({"model":read_value(p/"device/model"),"size_bytes":int(sectors)*512 if sectors is not None else None,
                      "rotational":number(read_value(p/"queue/rotational"))})
    gpus=[]
    for p in sorted((root/"class/drm").glob("card[0-9]*")):
        if not p.name[4:].isdigit():continue
        d=p/"device"
        vendor=read_value(d/"vendor")
        if vendor not in ("0x1002","0x8086"):continue
        gpus.append({"vendor_pci_id":vendor,"device_pci_id":read_value(d/"device"),
                     "vram_bytes":number(read_value(d/"mem_info_vram_total")),
                     "vram_used_bytes":number(read_value(d/"mem_info_vram_used")),
                     "gpu_busy_percent":number(read_value(d/"gpu_busy_percent")),
                     "pcie_current_speed":read_value(d/"current_link_speed"),
                     "pcie_current_width":number(read_value(d/"current_link_width"))})
    numa=[p for p in (root/"devices/system/node").glob("node[0-9]*") if p.name[4:].isdigit()]
    return {"disks":disks,"amd_intel_drm":gpus,"numa_nodes":len(numa) if numa else None}

def windows_memory():
    raw=command(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                 "Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory | ConvertTo-Json -Compress"])
    if raw is None:return None
    try:
        d=json.loads(raw)
        return {k:int(d[k])*1024 for k in ("TotalVisibleMemorySize","FreePhysicalMemory")}
    except (TypeError,ValueError,KeyError):return None

def windows_snapshot():
    # Fixed read-only WMI projection; excludes serial numbers, hostname and usernames.
    script=("$ErrorActionPreference='Stop'; "
            "$c=@(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors); "
            "$m=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,ConfiguredClockSpeed,DataWidth,TotalWidth); "
            "$o=Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory; "
            "$d=@(Get-CimInstance Win32_DiskDrive | Select-Object Model,Size,InterfaceType); "
            "@{cpu=$c;dimms=$m;os_memory=$o;disks=$d} | ConvertTo-Json -Depth 4 -Compress")
    raw=command(["powershell.exe","-NoProfile","-NonInteractive","-Command",script])
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None

def inventory():
    system=platform.system()
    win=windows_snapshot() if system=="Windows" else None
    return {"schema":1,"os":system,"os_release":platform.release(),"architecture":platform.machine(),
            "logical_cpus":os.cpu_count(),"cpu":linux_cpu() if system=="Linux" else None,
            "memory_bytes":linux_memory() if system=="Linux" else None,
            "windows_cim":win,"nvidia_gpus":gpu_query(GPU_FIELDS),
            "linux_devices":linux_devices() if system=="Linux" else None,
            "ram_channels":None,"ecc_enabled":None,"ssd_smart":None,"numa_topology":None,
            "note":"Board power not AC. PCIe current link may be idle. DIMM width not proof of active ECC. Null means not measured."}

def sample():
    return {"monotonic_s":time.monotonic(),"nvidia_gpus":gpu_query(SENSOR_FIELDS),
            "memory_bytes":linux_memory() if platform.system()=="Linux" else windows_memory() if platform.system()=="Windows" else None,
            "linux_drm":linux_devices()["amd_intel_drm"] if platform.system()=="Linux" else None,
            "wall_w":None}

def collect(seconds,interval):
    if not 0<=seconds<=3600 or not 1<=interval<=60:
        raise ValueError("seconds 0..3600, interval 1..60")
    inv=inventory()
    rows=[]
    if seconds:
        start=time.monotonic()
        while time.monotonic()-start<seconds:
            row=sample()
            row["elapsed_s"]=row.pop("monotonic_s")-start
            rows.append(row)
            remaining=seconds-(time.monotonic()-start)
            if remaining>0:time.sleep(min(interval,remaining))
    return {"inventory":inv,"samples":rows,"physical_ac_measured":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds",type=int,default=0)
    p.add_argument("--interval",type=int,default=2)
    p.add_argument("--out",type=Path,default=Path("out/hardware-inventory.json"))
    a=p.parse_args()
    result=collect(a.seconds,a.interval)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
