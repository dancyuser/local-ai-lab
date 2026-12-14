"""Offline consistency check for current architecture and research checkpoint."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def read(root, path):
    return json.loads((root / path).read_text(encoding="utf-8"))

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def validate(root=ROOT):
    tiers = {r["id"]: r for r in read(root, "builds/tiers.json")}
    t1, t2, t3 = (tiers[k] for k in ("1", "2", "3"))
    require(t1["gpu_count"] == [1, 1] and t1["initial_budget_rub"] == 100000, "Tier1 policy")
    require(t1["ram_gib"] == [64, 128] and t1["ssd_tb"] == [1, 2], "Tier1 capacity")
    require(t2["gpu_count"] == [2, 2] and t2["project_role"] == "primary", "Tier2 endpoint")
    require(t2["ram_gib"] == [128, 256] and t2["ssd_tb"] == [2, 4] and t2["vram_gib"] == [24, 48], "Tier2 capacity")
    require((t2["wall_w_preferred"], t2["wall_w_target"], t2["wall_w_hard_ceiling"]) == (700, 850, 1000), "Tier2 power")
    require((t2["single_session_context_min_target_tokens"], t2["single_session_context_target_tokens"]) == (262144, 524288), "Tier2 context")
    require(t3["project_role"] == "optional" and t3["wall_w_hard_ceiling"] == 1000, "Tier3 optional")
    watch = read(root, "marketplace/watch/targets.json")
    require(watch["initial_budget_rub"] == t1["initial_budget_rub"] and watch["primary_gpu_count"] == 2, "Market target drift")
    require((watch["preferred_modeled_ac_w"], watch["upper_modeled_ac_w"]) == (700, 850), "Market power drift")
    status = read(root, "docs/research-status.json")
    require(status["schema"] == 1 and status["policy"] == "decisions/0008-tier2-first.md", "Research policy")
    rows = status["workstreams"]
    by_id = {r["id"]: r for r in rows}
    require(bool(rows) and len(rows) == len(by_id), "Duplicate or empty workstream")
    require(len({r["issue"] for r in rows}) == len(rows), "Duplicate issue")
    for r in rows:
        require(type(r["issue"]) is int and r["issue"] > 0, "Invalid issue")
        require(r["priority"] in ("P0", "P1", "P2") and r["state"] in ("pending", "in_progress", "blocked", "complete"), "Invalid state")
        require(r["acceptance"].strip() and r["evidence"], "Missing acceptance/evidence")
        require(r["state"] != "blocked" or bool(r.get("blocker")), "Missing blocker")
        require(len(r["depends_on"]) == len(set(r["depends_on"])) and set(r["depends_on"]) <= by_id.keys(), "Invalid dependency")
        for path in r["evidence"]:
            p = (root / path).resolve()
            require(p.is_relative_to(root.resolve()) and p.is_file(), "Missing or unsafe evidence path")
    visiting, visited = set(), set()
    def visit(key):
        require(key not in visiting, "Dependency cycle")
        if key in visited:
            return
        visiting.add(key)
        for dep in by_id[key]["depends_on"]:
            visit(dep)
        visiting.remove(key)
        visited.add(key)
    for key in by_id:
        visit(key)
    return {"workstreams": len(rows), "tier2_gpu_count": 2, "tier3_optional": True}

if __name__ == "__main__":
    print(json.dumps(validate(), sort_keys=True))
