"""Compare one frozen weighted queue with a proposed allocation, offline.

Run from the repository root with python scripts/avito_queue_audit.py.
No arrivals, retries within the batch, page visits or elapsed time are modelled.
"""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from avito_queue import schedule


PROPOSED = ("fresh", "bundle", "refresh", "fresh", "backlog",
            "bundle", "fresh", "refresh", "fresh", "review",
            "bundle", "fresh", "refresh", "backlog", "bundle",
            "fresh", "refresh", "bundle", "fresh", "backlog")


def group(row, now):
    if row["failed"]:
        return "review"
    if row["refresh"]:
        return "refresh"
    if row["category"] == "bundle":
        return "bundle"
    if (not row["stale"] and now - 86400 <= row["stamp"] <= now
            and row["category"] not in ("accessory", "system", "other")):
        return "fresh"
    return "backlog"


def simulate(rows, now, width, position):
    # Use the scheduler's eligible set, with disjoint groups. Serve the
    # oldest first on fallback. Preserve the order of fresh candidates.
    left = sorted(rows, key=lambda r: r["since"])
    result = []
    fallback = Counter()
    for i in range(min(width, len(rows))):
        slot = PROPOSED[(position + i) % len(PROPOSED)]
        candidates = [r for r in left if group(r, now) == slot]
        if not candidates:
            fallback[slot] += 1
            job = left[0]
        elif slot == "fresh":
            job = max(candidates, key=lambda r: r["stamp"])
        else:
            job = candidates[0]
        left.remove(job)
        result.append(job)
    return result, fallback


def audit(db, width):
    now = time.time()
    run, log = db.execute("SELECT run,coverage FROM scans ORDER BY run DESC LIMIT 1").fetchone()
    log = json.loads(log or "{}")
    position = log.get("_queue_position", 0)
    total = db.execute("SELECT count(*) FROM qualified").fetchone()[0]
    rows = schedule(db, run, position, total, now)
    new, fallback = simulate(rows, now, width, position)

    def distribution(items):
        return Counter(group(r, now) for r in items)

    return dict(epoch=now, run=run, start_position=position, eligible=distribution(rows),
                recorded_slots=log.get("_queue_modes", {}),
                baseline_slots=Counter(r["slot"] for r in rows[:width]),
                baseline_groups=distribution(rows[:width]), proposed_groups=distribution(new),
                reassigned_from=fallback)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(__file__).resolve().parents[1]
                        / "private" / "avito" / "market.sqlite")
    parser.add_argument("--width", type=int, default=100)
    args = parser.parse_args()
    if args.width <= 0:
        parser.error("width must be positive")
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(":memory:")) as snapshot:
            source.backup(snapshot)
            snapshot.row_factory = sqlite3.Row
            print(json.dumps(audit(snapshot, args.width), indent=2))
