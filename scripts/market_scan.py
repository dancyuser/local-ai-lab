"""Offline hourly scan replay and privacy-minimized daily coverage export.

Collector-owned files are local only. No browser, network, scheduling, seller
identity, automatic PR publication, or canonical price promotion.
"""
import argparse
import hashlib
import json
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import market_watch as mw

SCHEMA = 1
CYCLE_FIELDS = {"schema", "started_at", "finished_at", "coverage", "observations"}
COVERAGE_FIELDS = {"target", "status", "normalized_rows"}
STATUSES = ("complete", "partial", "captcha", "blocked", "error", "not_run")


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def canonical_cycle(cycle):
    # Order of coverage/observations is not semantically relevant.
    return {**cycle,
            "started_at": mw.utc(cycle["started_at"]).isoformat(),
            "finished_at": mw.utc(cycle["finished_at"]).isoformat(),
            "coverage": sorted(cycle["coverage"], key=lambda r: r["target"]),
            "observations": sorted(
                ({**r, "observed_at": mw.utc(r["observed_at"]).isoformat(),
                  "flags": sorted(r["flags"])} for r in cycle["observations"]),
                key=lambda r: mw.canonical(r["url"]))}


def validate_cycle(cycle, policy, as_of):
    if not isinstance(cycle, dict) or set(cycle) != CYCLE_FIELDS:
        raise ValueError("strict scan schema")
    if type(cycle["schema"]) is not int or cycle["schema"] != SCHEMA:
        raise ValueError("scan schema version")
    start, end = mw.utc(cycle["started_at"]), mw.utc(cycle["finished_at"])
    if not start < end <= as_of:
        raise ValueError("invalid or future scan interval")
    if not isinstance(cycle["coverage"], list) or not isinstance(cycle["observations"], list):
        raise ValueError("coverage and observations must be arrays")
    targets = {r["id"] for r in policy["targets"]}
    coverage = {}
    for row in cycle["coverage"]:
        if not isinstance(row, dict) or set(row) != COVERAGE_FIELDS:
            raise ValueError("strict coverage schema")
        target = row["target"]
        if target not in targets or target in coverage:
            raise ValueError("unknown/duplicate coverage target")
        if row["status"] not in STATUSES:
            raise ValueError("unknown scan status")
        n = row["normalized_rows"]
        if type(n) is not int or n < 0 or (row["status"] == "not_run" and n):
            raise ValueError("invalid normalized row count")
        coverage[target] = row
    if set(coverage) != targets:
        raise ValueError("every policy target needs explicit coverage status")
    counts, seen = Counter(), set()
    for row in cycle["observations"]:
        mw.validate(row, policy, as_of)
        stamp, lid = mw.utc(row["observed_at"]), mw.canonical(row["url"])
        if not start <= stamp <= end or lid in seen:
            raise ValueError("observation outside cycle or duplicate listing")
        seen.add(lid)
        counts[row["target"]] += 1
    if any(counts[t] != row["normalized_rows"] for t, row in coverage.items()):
        raise ValueError("coverage/normalized row count mismatch")
    return canonical_cycle(cycle)


def replay(cycles, policy, as_of):
    """Replay the complete local archive from genesis; exact retries collapse."""
    unique = {}
    for raw in cycles:
        cycle = validate_cycle(raw, policy, as_of)
        unique[digest(cycle)] = cycle
    ordered = sorted(unique.values(), key=lambda r: mw.utc(r["started_at"]))
    events, latest, last_seen, audit = [], {}, {}, []
    previous_end = None
    for cycle in ordered:
        start, end = mw.utc(cycle["started_at"]), mw.utc(cycle["finished_at"])
        if previous_end is not None and start < previous_end:
            raise ValueError("overlapping or conflicting scan cycles")
        previous_end = end
        added = changed = unchanged = 0
        for row in cycle["observations"]:
            lid = mw.canonical(row["url"])
            stamp = mw.utc(row["observed_at"])
            if lid in last_seen and stamp <= last_seen[lid]:
                raise ValueError("nonmonotone listing observation")
            previous = latest.get(lid)
            if previous is None:
                added += 1
                events.append(row)
            elif mw.signature(previous) != mw.signature(row):
                changed += 1
                events.append(row)
            else:
                unchanged += 1
            latest[lid] = row
            last_seen[lid] = stamp
        audit.append({"finished_at": end, "coverage": cycle["coverage"],
                      "new": added, "changed": changed, "unchanged": unchanged})
    mw.validate_history(events, policy, as_of)
    return {"events": events, "latest": latest, "last_seen": last_seen, "audit": audit}


def daily_report(cycles, policy, day, as_of):
    """Aggregate completed UTC day only; no listing IDs, URLs, or seller fields."""
    start = datetime.combine(day, time.min, timezone.utc)
    end = start + timedelta(days=1)
    if as_of < end:
        raise ValueError("day not complete in UTC")
    # Validate even excluded records; do not silently discard invalid inputs.
    checked = [validate_cycle(c, policy, as_of) for c in cycles]
    result = replay([c for c in checked if mw.utc(c["finished_at"]) < end], policy, as_of)
    scans = [c for c in result["audit"] if start <= c["finished_at"] < end]
    targets = {r["id"]: {"status_counts": dict.fromkeys(STATUSES, 0),
                         "normalized_rows": 0, "fresh_listed_at_end": 0}
               for r in policy["targets"]}
    for scan in scans:
        for row in scan["coverage"]:
            target = targets[row["target"]]
            target["status_counts"][row["status"]] += 1
            target["normalized_rows"] += row["normalized_rows"]
    for lid, row in result["latest"].items():
        if (row["availability"] == "listed" and
                timedelta(0) <= end - result["last_seen"][lid] <=
                timedelta(days=policy["baseline_days"])):
            targets[row["target"]]["fresh_listed_at_end"] += 1
    return {"schema": SCHEMA, "day_utc": day.isoformat(),
            "cycle_count": len(scans),
            "event_counts": {k: sum(s[k] for s in scans)
                             for k in ("new", "changed", "unchanged")},
            "targets": targets, "baseline_days": policy["baseline_days"],
            "scope": "local observed archive only; not market coverage or confirmed stock",
            "purchase_ready": False}


def read_archive(directory):
    if not directory.is_dir():
        raise ValueError("archive directory missing")
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.json"))]


def write_once(path, value):
    """Exact reruns are harmless; differing output requires a separate path."""
    payload = packed(value) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if path.read_bytes() != payload:
            raise ValueError("output already exists with different content")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "daily"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--day")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    policy = mw.policy()
    mw.check_policy(policy)
    as_of = mw.utc(args.as_of)
    cycles = read_archive(args.archive)
    result = replay(cycles, policy, as_of)
    if args.command == "validate":
        print(json.dumps({"cycles": len(result["audit"]),
                          "events": len(result["events"]),
                          "distinct_listings": len(result["latest"]),
                          "live_collection": False}))
        return
    if not args.day or not args.out:
        parser.error("daily requires --day and --out")
    report = daily_report(cycles, policy, date.fromisoformat(args.day), as_of)
    write_once(args.out, report)
    print(json.dumps({"day_utc": report["day_utc"], "cycles": report["cycle_count"]}))


if __name__ == "__main__":
    main()
