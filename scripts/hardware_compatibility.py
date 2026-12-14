"""Reference-spec screening; unknown fit never becomes pass.
No physical tests, firmware modifications or cable wiring instructions.
"""
import json
import math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def read(path):return json.loads((ROOT/path).read_text(encoding="utf-8"))
def pcie_payload_gbs(gen,width):
    # Encoding-only theoretical per-direction payload; protocol overhead excluded.
    rates={1:(2.5,8/10),2:(5,8/10),3:(8,128/130),4:(16,128/130),5:(32,128/130)}
    if gen is None or width is None:return None
    if type(gen) is not int or gen not in rates or type(width) is not int or width not in (1,2,4,8,16):raise ValueError("invalid PCIe link")
    rate,encoding=rates[gen]
    return rate*encoding*width/8

def bridge_check(data,gpu_names,pitch_mm=None,bridges=None):
    b=data["bridge"];blocked=[];unknown=["physical_connector_revision","actual_link_training","sustained_bidirectional_p2p_and_errors","engine_parallelism","availability_and_price"]
    if len(gpu_names)!=2 or len(set(gpu_names))!=1:blocked.append("not_identical_pair_in_documented_scope")
    elif gpu_names[0] not in [b["target"]]+b["theoretical_only"]:blocked.append("gpu_not_in_reviewed_design_scope")
    if pitch_mm is not None:
        if not isinstance(pitch_mm,(int,float)) or not math.isfinite(pitch_mm) or pitch_mm<=0:raise ValueError("pitch")
        if abs(pitch_mm-b["pitch_mm"])>.05:blocked.append("connector_pitch_mismatch")
    else:unknown.append("connector_pitch_unverified")
    if bridges is not None and (type(bridges) is not int or not 1<=bridges<=3):raise ValueError("bridge count")
    if gpu_names==[b["target"]]*2:
        if bridges is None:unknown.append("bridge_population_unknown")
        elif bridges!=3:unknown.append("not_full_a100_bridge_population")
        nominal=b["per_bridge_one_direction_gbs"]*bridges if bridges and not blocked else None
    else:
        nominal=None
        unknown.append("ga102_link_rate_and_compatibility_not_established")
    return {"hard_blocks":blocked,"unknown_gates":unknown,"nominal_one_direction_gbs":nominal,
            "nominal_bidirectional_sum_gbs":nominal*2 if nominal is not None else None,
            "measured_gbs":None,"physical_fit_verified":False,"usable_pooled_vram":None,"evidence":b["evidence"]}

def evaluate(platform,devices,ram_gib,dimm_count,ssd_tb,data,hw,assumptions):
    board=next(b for b in data["boards"] if b["id"]==platform["board"])
    cpu=hw[platform["cpu"]];sockets=platform["sockets"];hard=[];unknown=[
        "actual_board_revision_bios_cpu_support","ecc_enabled_and_error_reporting","dimm_qvl_rank_population_speed",
        "gpu_dimensions_slot_spacing_and_case","pcie_negotiated_width_gen_and_p2p","nvme_boot_lane_sharing_heatsink",
        "psu_exact_revision_independent_cables_and_connectors","cooling_thermal_soak","circuit_and_actual_ac",
        "runtime_placement_and_task_quality","delivered_price_stock"]
    if cpu.get("socket") and cpu["socket"]!=board["socket"]:hard.append("reference_socket_mismatch")
    if sockets!=board["sockets"]:hard.append("reference_cpu_population_mismatch")
    if sockets!=1:hard.append("single_socket_policy")
    if dimm_count>board["dimm_slots"]:hard.append("dimm_slots_exceeded")
    if board["ram_max_gib"] is not None and ram_gib>board["ram_max_gib"]:hard.append("reference_ram_capacity_exceeded")
    if board["rdimm_support"] is None:unknown.append("reference_rdimm_support_unknown")
    if board["ordinary_gpu_slots_max"] is not None and len(devices)>board["ordinary_gpu_slots_max"]:hard.append("reference_full_gpu_slots_exceeded")
    if len(devices)>1:
        unknown.extend(["simultaneous_slot_population","multi_gpu_topology_and_runtime","additional_cooling_cable_case_cost"])
    if len({g["backend"] for g in devices})>1:unknown.append("mixed_backend_one_model_not_qualified")
    if any(g["arch"]=="sm_70" for g in devices):unknown.append("volta_runtime_and_passive_cooling")
    if ssd_tb>1:unknown.append("additional_storage_ports_or_adapter_and_cost")
    nominal=[hw[g["hardware_id"]].get("nominal_gpu_w") for g in devices]
    dc=None;ac=None
    if cpu.get("tdp_w") is not None and all(v is not None for v in nominal):
        low,high=assumptions["other_dc_w"];efflow,effhigh=assumptions["efficiency"]
        base=cpu["tdp_w"]*sockets+sum(nominal)
        dc=[base+low,base+high];ac=[math.floor(dc[0]/effhigh),math.ceil(dc[1]/efflow)]
        if dc[0]>data["psu"]["rated_dc_w"]:hard.append("nominal_dc_scenario_over_psu")
        elif dc[1]>data["psu"]["rated_dc_w"]:unknown.append("nominal_dc_scenario_crosses_psu")
        if ac[0]>1000:hard.append("nominal_ac_scenario_over_project_ceiling")
        elif ac[1]>1000:unknown.append("nominal_ac_scenario_crosses_project_ceiling")
        if ac[1]>850:unknown.append("nominal_ac_scenario_above_normal_target")
    else:unknown.append("nominal_power_missing")
    return {"hard_blocks":hard,"unknown_gates":unknown,"reference_socket":board["socket"],
            "reference_dimm_slots":board["dimm_slots"],"reference_ram_max_gib":board["ram_max_gib"],
            "max_populated_channels":min(dimm_count,board["channels"]),"reference_pcie_options":board["pcie_options_reported"],
            "reference_storage":board.get("storage_reference"),"actual_pcie_links":None,"nominal_dc_scenario_w":dc,"nominal_ac_scenario_w":ac,"measured_ac_w":None,
            "purchase_ready":False,"fit_verified":False,"source_ids":board["source_ids"]}
