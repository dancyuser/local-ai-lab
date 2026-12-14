"""Verify immutable normalized evidence and the derived database contract."""
import argparse, hashlib, json, re, sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "benchmarks/community"
LOCK = BASE / "snapshot-lock.json"
TABLES = {"benchmark_sources", "benchmark_runs", "benchmark_metrics", "discovery_results",
          "staged_custom_samples", "marketplace", "legacy_benchmarks", "paired_experiments"}

def verify(directory, manifest, catalog):
    if manifest.get("lock_version") != 1 or manifest.get("schema_version") != 1:
        raise ValueError("unsupported lock/schema version")
    names = set()
    rows = 0
    for item in manifest["files"]:
        name = item["path"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.jsonl", name) or name in names:
            raise ValueError("invalid or duplicate snapshot path: " + name)
        names.add(name)
        p = directory / name
        if p.is_symlink() or not p.is_file():
            raise ValueError("missing or nonregular snapshot: " + name)
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError("snapshot digest mismatch: " + name)
        records = [json.loads(line) for line in data.splitlines() if line.strip()]
        if len(records) != item["rows"]:
            raise ValueError("snapshot row count mismatch: " + name)
        for r in records:
            if not isinstance(r, dict) or r.get("source") not in catalog or not all(
                isinstance(r.get(k), str) and r[k] for k in ("path", "revision", "blob_sha")
            ):
                raise ValueError("invalid provenance: " + name)
        rows += len(records)
    actual = {p.name for p in directory.glob("*.jsonl")}
    if actual != names:
        raise ValueError("unlocked snapshot files: " + str(sorted(actual - names)))
    return {"files": len(names), "input_rows": rows}

def check_database(path, manifest):
    if not path.is_file():
        raise ValueError("database missing")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != manifest["schema_version"]:
            raise ValueError("database schema version mismatch")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("database integrity failed")
        minima = manifest["minimum_counts"]
        if set(minima) != TABLES:
            raise ValueError("unexpected checkpoint tables")
        result = {}
        for table, minimum in minima.items():
            count = db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            if count < minimum:
                raise ValueError(f"coverage regression: {table} {count} < {minimum}")
            result[table] = count
        return result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshots", type=Path, default=BASE / "snapshots")
    p.add_argument("--db", type=Path)
    args = p.parse_args()
    manifest = json.loads(LOCK.read_text(encoding="utf-8"))
    catalog = {s["id"] for s in json.loads((BASE / "sources.json").read_text(encoding="utf-8"))}
    print(json.dumps(verify(args.snapshots, manifest, catalog), sort_keys=True))
    if args.db:
        print(json.dumps(check_database(args.db, manifest), sort_keys=True))

if __name__ == "__main__":
    main()
