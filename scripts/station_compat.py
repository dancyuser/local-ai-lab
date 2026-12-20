"""Reference checks for one-CPU market builds. Never authorizes purchases."""
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _key(name):
    return re.sub(r"[\s_-]", "", name.casefold())


CATALOG = _read("datasets/station_compat.json")
SOURCES = {row["id"]: row["url"] for row in _read("sources/registry.json") if row.get("url")}
SOURCES.update(CATALOG["source_urls"])
BOARDS = {b["id"]: b for b in _read("compatibility/boards-2026-12-14.json")["boards"]}
for details in CATALOG["boards"]:
    base = BOARDS.get(details["id"], {})
    refs = list(dict.fromkeys(base.get("source_ids", []) + details["source_ids"]))
    BOARDS[details["id"]] = {**base, **details, "source_ids": refs}

INDEX = {}
for board in BOARDS.values():
    name = board["name"]
    INDEX["board", _key(name)] = INDEX["board", _key(board["id"])] = board
    if not board.get("require_brand"):
        short = re.sub(r"^(?:Huananzhi|Machinist|Supermicro|ASRock Rack|ASUS) ", "", name)
        INDEX["board", _key(short)] = board

for row in _read("hardware/registry.json"):
    if row.get("socket") and row.get("tdp_w"):
        role = "cpu"
    elif row.get("nominal_gpu_w"):
        role = "gpu"
    else:
        continue
    name = row["name"].split(" / ")[0]
    if row["id"] == "H01":
        row["source_ids"] = ["GPU-3090"]
    for alias in (name, row["id"], re.sub(r"^(?:Xeon|EPYC|Tesla|Intel Core) ", "", name)):
        INDEX[role, _key(alias)] = row

for item in CATALOG["components"]:
    INDEX[item["role"], _key(item["name"])] = item
    if item["role"] == "cpu":
        INDEX["cpu", _key(item["name"].removeprefix("EPYC "))] = item
        INDEX["cpu", _key(item["id"])] = item

GPU_KEYS = {"rtx309024gb": "rtx3090", "309024": "rtx3090", "306012": "rtx306012gb",
            "4060ti16": "rtx4060ti16gb", "5060ti16": "rtx5060ti16gb",
            "a4000": "rtxa4000", "a4500": "rtxa4500", "a5000": "rtxa5000"}


def _cpu_series(cpu):
    """Use only an identified CPU. OEM silicon still needs a support-list check."""
    name = cpu.get("name", "")
    if re.fullmatch(r"Xeon E5-[0-9A-Z]+ v4", name):
        return "xeon_v4"
    if re.fullmatch(r"EPYC 7[3457]73X", name):
        return "epyc_7003x"
    m = re.fullmatch(r"EPYC 7[A-Z0-9]{2}([123])P?", name)
    return "epyc_700" + m[1] if m else None


def _memory(text):
    m = re.fullmatch(r"(?:ddr([345]))?(?:ecc)?(3dslrdimm|l?rdimm|udimm)?"
                     r"(\d{1,2})[xх×](\d{1,3})(?:gib|gb|гб)(?:[0-9]{4})?", text)
    if not m:
        return None, None, 0, 0
    return int(m[1]) if m[1] else None, m[2], int(m[3]), int(m[4])


def _reference_checks(board, cpu, ram, gpu_count, errors, unknowns):
    generation, kind, count, size = _memory(ram)
    unknowns.append("board_revision")
    if cpu and cpu["socket"] != board["socket"]:
        errors.append("socket_mismatch")
    if board["sockets"] != 1:
        errors.append("single_socket_policy")
    if cpu.get("tdp_w", 0) > board.get("max_tdp_w", math.inf):
        errors.append("cpu_tdp_exceeded")
    series = _cpu_series(cpu)
    if series and series.startswith("epyc_") and "epyc_series" in board:
        if int(series[5:9]) not in board["epyc_series"]:
            errors.append("cpu_generation_unsupported")
    if series in board.get("bios_min", {}):
        unknowns.append("minimum_bios")
    if count > board["dimm_slots"]:
        errors.append("dimm_slots_exceeded")
    if board["ram_max_gib"] is None:
        unknowns.append("ram_capacity_limit")
    elif count * size > board["ram_max_gib"]:
        errors.append("ram_capacity_exceeded")
    if size > board.get("reference_module_gib", math.inf):
        unknowns.append("above_reference_dimm_size")
    generations = {int(d) for d in re.findall("ddr([345])", ram)}
    if len(generations) > 1:
        errors.append("mixed_ddr_generations")
    elif generations and board.get("ddr") and not generations.intersection(board["ddr"]):
        errors.append("ddr_generation_mismatch")
    elif not generation:
        unknowns.append("ddr_generation")
    if 3 in generations:
        unknowns.append("ddr3_cpu_support")
    sizes = board.get("sizes_gib", {})
    if kind == "3dslrdimm":
        kind = "3ds_lrdimm"
    if kind in sizes and size:
        if size not in sizes[kind]:
            errors.append("unsupported_dimm_size")
    elif kind == "lrdimm" and board["id"] != "H13":
        unknowns.append("lrdimm_support")
    elif kind == "rdimm" and board["rdimm_support"] is False:
        errors.append("rdimm_unsupported")
    elif kind != "rdimm" or board["rdimm_support"] is None:
        unknowns.append("dimm_type_support")
    if kind == "udimm" and board.get("ecc_required"):
        errors.append("unbuffered_dimm_unsupported")
    if board.get("ecc_required"):
        unknowns.append("ecc_requirement_met")
    slots = board["ordinary_gpu_slots_max"]
    if slots is None:
        unknowns.append("gpu_slot_count")
    elif gpu_count > slots:
        errors.append("gpu_slots_exceeded")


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
    for role in ("board", "cpu", "gpu", "gpu2", "psu", "cooler", "case"):
        if role == "gpu2" and not parts.get(role):
            continue
        model = _key(parts.get(role) or "")
        if role.startswith("gpu"):
            model = GPU_KEYS.get(model, model)
        spec = INDEX.get((role.rstrip("2"), model))
        if spec:
            refs[role] = spec
            sources.update(spec.get("source_ids", []))
            if not spec.get("source_ids"):
                unknowns.append("unsourced_" + role)
        elif role in ("board", "cpu", "gpu", "gpu2"):
            unknowns.append("unrecognized_" + role)
    board = refs.get("board")
    cpu = refs.get("cpu", {})
    gpu_count = 2 if parts.get("gpu2") else 1
    ram = _key(parts.get("ram") or "")
    _, _, count, size = _memory(ram)
    if not count or not size:
        unknowns.append("dimm_population")
    if board:
        _reference_checks(board, cpu, ram, gpu_count, errors, unknowns)
    cooler = refs.get("cooler")
    if cooler and not cooler.get("sockets"):
        unknowns.append("cooler_socket_support")
    elif cooler and board and board["socket"] not in cooler["sockets"]:
        errors.append("cooler_socket_mismatch")
    if cooler and not cooler.get("height_mm"):
        unknowns.append("cooler_height")
    elif cooler and "case" in refs and cooler["height_mm"] > refs["case"]["cpu_cooler_mm"]:
        errors.append("cooler_height_exceeded")
    if gpu_count == 2:
        unknowns.append("dual_gpu_topology_and_runtime")
    watts = [cpu.get("tdp_w")] + [
        refs.get(role, {}).get("nominal_gpu_w") for role in ("gpu", "gpu2")[:gpu_count]]
    nominal = sum(watts) if all(watts) else None
    psu = re.fullmatch(r"(\d{3,4})(?:w|вт)", _key(parts.get("psu") or ""))
    rated = int(psu[1]) if psu else refs.get("psu", {}).get("rated_dc_w")
    if not rated or not nominal:
        unknowns.append("power_balance")
    elif nominal >= rated:
        errors.append("cpu_gpu_nominal_no_psu_headroom")
    return dict(status="incompatible" if errors else "unknown", errors=errors,
                unknowns=unknowns, purchase_ready=False, ram_gib=count * size or None,
                cpu_gpu_nominal_w=nominal, psu_rated_w=rated, source_ids=sorted(sources),
                hardware_ids={k: v["id"] for k, v in refs.items() if "id" in v})


def _screen_reference(parts, out, get):
    board = BOARDS.get(out["hardware_ids"].get("board"))
    if not board:
        return
    errors, unknown = out["errors"], out["unknowns"]
    fields = out["evidence"]

    def value(key):
        return fields.get(key, {}).get("value")

    def exceeded(key, maximum, label):
        if value(key) is not None and maximum is not None and value(key) > maximum:
            errors.append(label)

    if value("ecc_requirement_met") is True and "ecc_requirement_met" in unknown:
        unknown.remove("ecc_requirement_met")
    if value("chipset") and board.get("chipsets"):
        chipset = re.sub("^intel", "", _key(value("chipset")))
        if chipset not in {x.casefold() for x in board["chipsets"]}:
            unknown.append("chipset_conflicts_with_reference")
    if (value("vrm_phases") and board.get("vrm_phases") and
            value("vrm_phases") != board["vrm_phases"]):
        unknown.append("vrm_conflicts_with_reference")
    if value("eps_available") is not None and board.get("eps8", 0) > value("eps_available"):
        errors.append("board_eps_shortfall")
    _, _, count, size = _memory(_key(parts.get("ram") or ""))
    exceeded("active_channels", board.get("channels"), "channel_count_exceeded")
    if count:
        exceeded("active_channels", count, "more_channels_than_dimms")
    population = board.get("population", {})
    if population and count:
        slots = get("dimm_slots_used", list)
        if slots is not None:
            if not all(isinstance(s, str) and s.strip() for s in slots):
                unknown.append("invalid_dimm_slots")
            else:
                normalized = [s.strip().upper().removeprefix("DIMM") for s in slots]
                if len(set(normalized)) != count or len(normalized) != count:
                    errors.append("dimm_slot_count_mismatch")
                elif str(count) in population and set(population[str(count)]) != set(normalized):
                    unknown.append("outside_recommended_dimm_population")
                elif str(count) not in population:
                    unknown.append("unbalanced_dimm_population")
    rev = re.fullmatch(r"(?:(?:rev(?:ision)?\.?|v)\s*)?(\d+\.\d+)",
                       (value("board_revision") or "").strip(), re.I)
    if rev:
        unknown.remove("board_revision")
        if board.get("revision") and rev[1] != board["revision"]:
            errors.append("revision_mismatch")
    elif value("board_revision"):
        unknown.append("unparsed_board_revision")
    cpu = INDEX.get(("cpu", _key(parts.get("cpu") or "")), {})
    series = _cpu_series(cpu)
    if board.get("revision_requirements"):
        rules = board["revision_requirements"]["2.x"]
        requires_rev2 = (series == "epyc_" + str(rules["series"]) or
                         (out["ram_gib"] or 0) > rules["ram_above_gib"] or
                         size > rules["module_above_gib"])
        if value("operating_mt_s") is not None:
            requires_rev2 |= value("operating_mt_s") > rules["clock_above_mt_s"]
        if requires_rev2:
            if not rev:
                unknown.append("requires_pcb_2x")
            elif not rev[1].startswith("2."):
                errors.append("requires_pcb_2x")
    minimum = board.get("bios_min", {}).get(series)
    if minimum:
        version = re.fullmatch(r"(\d+)\.(\d+)[a-z]?", (value("bios") or "").strip(), re.I)
        if version:
            unknown.remove("minimum_bios")
            if tuple(map(int, version.groups())) < tuple(map(int, minimum.split("."))):
                errors.append("bios_too_old")
    for role in ("gpu", "gpu2") if parts.get("gpu2") else ("gpu",):
        for suffix, field in (("min_lanes", "pcie_lanes_max"), ("min_generation", "pcie_gen_max")):
            exceeded(role + "_" + suffix, board.get(field), role + "_" + suffix + "_above_board_limit")
    if "oculink_count" in fields and "slot2_mode" in fields and board["id"] == "H13":
        if value("oculink_count") and value("slot2_mode").lower() in ("x8", "x16"):
            errors.append("slot2_oculink_conflict")


def engineering(parts, evidence, reserve_pct=20):
    """Screen sourced facts for one exact system. Reserve is a scenario parameter."""
    if type(reserve_pct) is not int or not 0 <= reserve_pct <= 100:
        raise ValueError("reserve_pct")
    out = check_station(parts)
    errors, unknown = out["errors"], out["unknowns"]
    facts = {}

    def get(key, kind=int):
        record = evidence.get(key)
        if not isinstance(record, dict):
            unknown.append(key)
            return None
        value = record.get("value")
        if (record.get("confidence") not in ("manufacturer", "observed")
                or not isinstance(record.get("source"), str) or not record["source"].strip()
                or type(value) is not kind
                or (kind is int and value < 0)
                or (kind is str and not value.strip())):
            unknown.append(key)
            return None
        facts[key] = record
        return value

    def limit(name, required, available):
        if required is not None and available is not None and required > available:
            errors.append(name)

    for key in ("board_revision", "bios", "chipset", "dimm_type", "ssd_interface"):
        get(key, str)
    for key in ("vrm_phases", "dimm_rank", "chip_density_gbit", "active_channels"):
        get(key)
    for key, kind in (("operating_mt_s", int), ("oculink_count", int), ("slot2_mode", str)):
        if key in evidence:
            get(key, kind)
    for key in ("revision_matches_manual", "cpu_listed_for_bios", "ecc_requirement_met",
                "dimm_population_valid", "ssd_boot_supported", "ssd_lane_map_valid",
                "cooler_mount_matches", "case_board_fit", "psu_cables_approved",
                "airflow_validated"):
        if get(key, bool) is False:
            errors.append(key + "_failed")
    for need, capacity in (
            ("cooler_height_mm", "case_cooler_mm"), ("ram_height_mm", "cooler_ram_mm"),
            ("cpu_lanes_used", "cpu_lanes"), ("eps_required", "eps_available"),
            ("pcie8_required", "pcie8_independent"), ("pcie16pin_required", "pcie16pin_available")):
        limit(need + "_exceeded", get(need), get(capacity))

    occupied = set()
    for role in (["gpu", "gpu2"] if parts.get("gpu2") else ["gpu"]):
        for suffix in ("length_mm", "height_mm", "thickness_mm", "physical_width",
                       "min_generation", "min_lanes"):
            limit(role + "_" + suffix + "_exceeded", get(role + "_" + suffix),
                  get(role + "_available_" + suffix))
        first, span = get(role + "_slot"), get(role + "_span")
        if first and span:
            limit(role + "_case_slots", first + span - 1, get("case_slots"))
            interval = (first, first + span)
            if any(first < end and start < first + span for start, end in occupied):
                errors.append("gpu_slot_overlap")
            occupied.add(interval)
        else:
            unknown.append(role + "_slot_layout")

    other = get("other_dc_w")
    nominal = out["cpu_gpu_nominal_w"]
    rated = out["psu_rated_w"]
    if other and nominal and rated:
        total = nominal + other
        target = math.ceil(total * (100 + reserve_pct) / 100)
        out["scenario"] = dict(dc_w=total, reserve_pct=reserve_pct,
                               target_w=target, margin_w=rated - target)
        if target > rated:
            unknown.append("below_scenario_target")
    else:
        unknown.append("system_dc_budget")
    out["evidence"] = facts
    _screen_reference(parts, out, get)
    out.update(status="incompatible" if errors else "unknown", unknowns=sorted(set(unknown)))
    return out


def report():
    board = BOARDS["B-X10SRL"]
    reference = {
        "source": SOURCES["MB-X10SRL"], "confidence": "manufacturer_model_only",
        "chipset": board["chipsets"][0], "form": board["form"], "max_tdp_w": board["max_tdp_w"],
        "bios_v4_min": board["bios_min"]["xeon_v4"], "ecc_required": board["ecc_required"],
        "sizes_gib": board["sizes_gib"], "sata3": 10,
        "physical_x16": [{"generation": 3, "electrical": 8}] * 2,
    }
    boards = [{**b, "confidence": "retailer_only" if b["id"] == "H112" else "manufacturer_model_only",
               "verified_revision": None} for b in BOARDS.values()]
    refs = {k for b in boards + CATALOG["components"] for k in b["source_ids"]} | {"GPU-3090"}
    return {"purchase_ready": False, "X10SRL-F": reference, "boards": boards,
            "components": CATALOG["components"], "source_urls": {k: SOURCES[k] for k in sorted(refs)}}
