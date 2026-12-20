"""Reference checks for one-CPU market builds. Never authorizes purchases."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _key(name):
    return re.sub(r"[\s_-]", "", name.casefold())


BOARDS = {b["id"]: b for b in _read("compatibility/boards-2026-12-14.json")["boards"]}
INDEX = {}
for row in _read("hardware/registry.json"):
    if row["id"] in BOARDS:
        role = "board"
    elif row.get("socket") and row.get("tdp_w"):
        role = "cpu"
    elif row.get("nominal_gpu_w"):
        role = "gpu"
    else:
        continue
    name = row["name"].split(" / ")[0]
    for alias in (name, row["id"], re.sub(
            r"^(?:Xeon|Huananzhi|Machinist|Supermicro|ASRock Rack|ASUS|Tesla) ", "", name)):
        INDEX[role, _key(alias)] = row


def check_station(parts):
    """Input is role -> canonical model, never free-form ad copy."""
    errors = []
    unknowns = ["bios_cpu_support", "dimm_qvl", "pcie_clearance_and_lanes",
                "psu_connectors_and_transients", "cooler_mount_and_thermals",
                "case_fit", "ssd_boot_and_lane_sharing"]
    for role in ("gpu", "board", "cpu", "ram", "ssd", "psu", "cooler", "case"):
        if not parts.get(role):
            unknowns.append("missing_" + role)
    refs = {}
    sources = set()
    for role in ("board", "cpu", "gpu", "gpu2"):
        if role == "gpu2" and not parts.get(role):
            continue
        model = _key(parts.get(role) or "")
        if role.startswith("gpu"):
            model = {"rtx306012gb": "rtx3060", "rtx309024gb": "rtx3090"}.get(model, model)
        spec = INDEX.get((role.rstrip("2"), model))
        if spec:
            refs[role] = spec
            sources.update(spec.get("source_ids", []))
        else:
            unknowns.append("unrecognized_" + role)
    board = BOARDS.get(refs.get("board", {}).get("id"))
    cpu = refs.get("cpu", {})
    gpu_count = 2 if parts.get("gpu2") else 1
    ram = _key(parts.get("ram") or "")
    layout = re.fullmatch(r"(?:ddr4)?(?:ecc)?(?:l?rdimm|udimm)?(\d{1,2})[xх×](\d{1,3})(?:gib|gb|гб)(?:[0-9]{4})?", ram)
    count, size = map(int, layout.groups()) if layout else (0, 0)
    if not count or not size:
        unknowns.append("dimm_population")
    if board:
        sources.update(board["source_ids"])
        if cpu and cpu["socket"] != board["socket"]:
            errors.append("socket_mismatch")
        if board["sockets"] != 1:
            errors.append("single_socket_policy")
        if count > board["dimm_slots"]:
            errors.append("dimm_slots_exceeded")
        if board["ram_max_gib"] is None:
            unknowns.append("ram_capacity_limit")
        elif count * size > board["ram_max_gib"]:
            errors.append("ram_capacity_exceeded")
        if "lrdimm" in ram:
            unknowns.append("lrdimm_support")
        elif "rdimm" in ram and board["rdimm_support"] is False:
            errors.append("rdimm_unsupported")
        elif "rdimm" not in ram or board["rdimm_support"] is None:
            unknowns.append("dimm_type_support")
        slots = board["ordinary_gpu_slots_max"]
        if slots is None:
            unknowns.append("gpu_slot_count")
        elif gpu_count > slots:
            errors.append("gpu_slots_exceeded")
    if gpu_count == 2:
        unknowns.append("dual_gpu_topology_and_runtime")
    watts = [cpu.get("tdp_w")] + [
        refs.get(role, {}).get("nominal_gpu_w") for role in ("gpu", "gpu2")[:gpu_count]]
    nominal = sum(watts) if all(watts) else None
    psu = re.fullmatch(r"(\d{3,4})(?:w|вт)", _key(parts.get("psu") or ""))
    if not psu or not nominal:
        unknowns.append("power_balance")
    elif nominal >= int(psu[1]):
        errors.append("cpu_gpu_nominal_no_psu_headroom")
    return dict(status="incompatible" if errors else "unknown", errors=errors,
                unknowns=unknowns, purchase_ready=False, ram_gib=count * size or None,
                cpu_gpu_nominal_w=nominal, source_ids=sorted(sources),
                hardware_ids={k: v["id"] for k, v in refs.items()})
