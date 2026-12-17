"""Build a review-only Market Watch inbox from public daily exports. Never push automatically."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import market_watch as watch


def encode(rows):
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" for row in rows)


def receive(archives, history):
    policy = watch.policy()
    watch.check_policy(policy)
    now = datetime.now(timezone.utc)
    latest = watch.validate_history(history, policy, now)
    staged = list(history)
    by_event = {(watch.canonical(x["url"]), watch.utc(x["observed_at"])): x for x in history}
    batches = {}
    for path in sorted(archives):
        with ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            day = manifest["day"]
            if (manifest.get("private") is not False or not manifest.get("staging_only")
                    or manifest.get("schema") != 1 or path.name != day + "-data.zip"
                    or day != datetime.fromisoformat(day).date().isoformat() or day in batches):
                raise ValueError("Wrong archive type or date")
            data = archive.read("batch.jsonl")
            rows = [json.loads(line) for line in data.splitlines() if line.strip()]
            if len(rows) != manifest["counts"]["batch"]:
                raise ValueError("Batch length mismatch")
            ids = set()
            fresh = []
            for row in rows:
                watch.validate(row, policy, now)
                lid = watch.canonical(row["url"])
                if lid in ids:
                    raise ValueError("Repeated ID in daily batch")
                ids.add(lid)
                at = watch.utc(row["observed_at"])
                prior = by_event.get((lid, at))
                if prior and prior != row:
                    raise ValueError("Conflicting event at same timestamp")
                if lid in latest and at <= watch.utc(latest[lid]["observed_at"]):
                    continue
                fresh.append(row)
            result = watch.triage(staged, fresh, policy, now)
            staged.extend(result["events"])
            latest = watch.validate_history(staged, policy, now)
            for event in result["events"]:
                by_event[watch.canonical(event["url"]), watch.utc(event["observed_at"])] = event
            batches[day] = dict(provisional=manifest["provisional"], rows=rows, skipped=len(rows)-len(fresh),
                                coverage=result["coverage"], events=result["events"])
    return batches, staged


def build(daily, output, ledger):
    archives = list(daily.glob("????-??-??-data.zip"))
    if not archives:
        raise ValueError("Missing daily archives")
    history = watch.read_lines(ledger)
    batches, staged = receive(archives, history)
    replay, repeated = receive(archives, staged)
    if staged != repeated or any(x["events"] for x in replay.values()):
        raise ValueError("Replay changed event history")
    summary = dict(schema=1, review_only=True, automatic_promotion=False,
                   days={}, base_events=len(history), new_events=len(staged)-len(history),
                   repeated_events=0, distinct_ids=len({watch.canonical(r["url"]) for r in staged}))
    output.mkdir(parents=True, exist_ok=True)
    for day, batch in batches.items():
        content = encode(batch["rows"]).encode("utf8")
        (output / (day + "-batch.jsonl")).write_bytes(content)
        summary["days"][day] = dict(provisional=batch["provisional"], received=len(batch["rows"]),
                                    skipped=batch["skipped"], triage=batch["coverage"],
                                    sha256=hashlib.sha256(content).hexdigest())
    events = encode(staged[len(history):]).encode("utf8")
    (output / "events.jsonl").write_bytes(events)
    summary["events_sha256"] = hashlib.sha256(events).hexdigest()
    (output / "receipt.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily", type=Path, default=watch.ROOT/"private/avito/daily")
    parser.add_argument("--out", type=Path, default=watch.ROOT/"private/avito/incoming")
    parser.add_argument("--ledger", type=Path, default=watch.DIR/"observations.jsonl")
    args = parser.parse_args()
    print(json.dumps(build(args.daily, args.out, args.ledger)))
