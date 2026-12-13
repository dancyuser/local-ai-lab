"""Validate registry IDs and references. Run from any directory."""
import json
from pathlib import Path
root = Path(__file__).resolve().parents[1]
paths = ["sources/registry.json", "hardware/registry.json", "marketplace/registry.json", "models/registry.json", "engines/registry.json", "benchmarks/registry.json", "builds/tiers.json", "optimizations/registry.json", "compatibility/matrix.json"]
data = {p: json.loads((root/p).read_text(encoding="utf-8")) for p in paths}
ids = {}
for p, rows in data.items():
    if p.endswith("matrix.json"):
        continue
    values = [r["id"] for r in rows]
    assert len(values) == len(set(values)), f"Duplicate ID: {p}"
    ids[p] = set(values)
for p, rows in data.items():
    for row in rows:
        for field, target in [("source_ids", "sources/registry.json"), ("primary_ids", "sources/registry.json"), ("hardware_ids", "hardware/registry.json")]:
            assert set(row.get(field, [])) <= ids[target], (p, field, row)
        for field, target in [("model_id","models/registry.json"), ("engine_id","engines/registry.json"), ("hardware_id","hardware/registry.json"), ("marketplace_id","marketplace/registry.json")]:
            if row.get(field) is not None:
                assert row[field] in ids[target], (p, field, row)
# Archive evidence: each expected image is indexed exactly once per archive.
expected_archives = {"motherboard-20261212": (260, 87), "ram-20261212": (19, 9), "gpu-motherboard-20261213": (163, 66), "parcel-20261213": (329, 103)}
coverage = {name: [] for name in expected_archives}
for row in data["marketplace/registry.json"]:
    for evidence in row.get("archive_evidence", []):
        archive = evidence["archive"]
        assert archive in coverage, ("Unknown archive", archive)
        start, end = evidence["image_ordinals"]
        assert type(start) is int and type(end) is int and 1 <= start <= end <= expected_archives[archive][0], (row["id"], evidence)
        coverage[archive].append((start, end))
    if row.get("price_basis") is not None:
        assert row["price_basis"] in {"per_module", "lot", "unverified"}, row["id"]
        if row["price_basis"] == "per_module":
            assert row["ram_gib"] == row["ram_module_gib"] and row["ram_gib"] > 0, row["id"]
        if row["price_basis"] == "unverified":
            assert row.get("ram_gib") is None, row["id"]
    if row.get("source_type") == "retailer_web_snapshot":
        assert row.get("url", "").startswith("https://"), row["id"]
        assert row.get("retailer") and row.get("product"), row["id"]
        assert row["availability"] in {"listed_in_stock", "out_of_stock", "unverified"}, row["id"]
        assert row.get("budget_eligible") is False, row["id"]  # Until local stock and price reconfirmed.
        assert type(row.get("source_snapshot_age_days_approx")) is int and row["source_snapshot_age_days_approx"] >= 0, row["id"]
for archive, ranges in coverage.items():
    n, groups = expected_archives[archive]
    assert len(ranges) == groups, (archive, "group count")
    ordinals = sorted(i for start, end in ranges for i in range(start, end + 1))
    assert ordinals == list(range(1, n + 1)), (archive, "missing or duplicated image ordinal")
    print("OK:", archive, n, "images;", groups, "groups")
print("OK:", sum(map(len, data.values())), "records")
