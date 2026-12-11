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
print("OK:", sum(map(len, data.values())), "records")
