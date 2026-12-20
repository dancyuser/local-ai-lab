"""Compare historical completion and filter-checked coverage in one read-only snapshot.

Run python scripts/avito_coverage_audit.py [--all] [--home private/avito].
Timestamps describe individual observations, not a simultaneous market snapshot.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

import avito_flow
import avito_sweep


def route(item, history, now):
    chain = item["chain"]
    dates = [datetime.fromisoformat(page["at"]) for page in chain]
    missing = item["next"]
    end = chain[-1]["state"] if chain else None
    if missing:
        status = "incomplete"
        if item["duplicate"]:
            reason = "duplicate_page"
        elif item["beyond"]:
            reason = "gap_before_verified_pages"
        elif end == "probe":
            reason = "probe_unresolved"
        else:
            reason = "missing_verified_page"
    else:
        status = "inferred" if end in ("single", "no-next") else "explicit"
        reason = end
    return dict(target=item["target"], rf=item["rf"], status=status, reason=reason,
                history_completed=bool(history.get("completed") or history.get("previous_completed")),
                history_ended=history.get("ended") or history.get("previous_ended"), history_blocked=history.get("blocked"),
                history_revisited=bool(history.get("revisited")),
                next_required=missing or None, verified_pages=len(chain),
                rating_local_pages=sum(p["rating"] == "local" for p in chain),
                oldest=min(dates).isoformat() if dates else None,
                newest=max(dates).isoformat() if dates else None,
                oldest_age_hours=round((now-min(dates)).total_seconds()/3600, 2) if dates else None)


def audit(home, show_all=False):
    cfg = json.loads((home/"config.json").read_text(encoding="utf-8-sig"))
    revision = cfg["audit_revision"]
    uri = (home/"market.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        history = avito_flow.coverage(db)
        items = avito_sweep.inspect(db, cfg["groups"], revision)
        return summarize(db, items, revision, history, show_all)


def summarize(db, items, revision, history, show_all=True):
    from avito_observations import coverage_gaps, replay_status
    rows = []
    now = datetime.now(timezone.utc)
    for item in items:
        key = item["target"], item["rf"]
        row = route(item, history.get(key, {}), now)
        if item["next"]:
            check = db.execute("""SELECT at, json_extract(report,'$.reason') AS reason
                FROM filter_checks WHERE target=? AND rf=? AND page=?
                AND json_extract(report,'$.version')=? ORDER BY rowid DESC LIMIT 1""",
                (*key, item["next"], revision)).fetchone()
            row["last_check_required_page"] = dict(check) if check else None
        rows.append(row)
    counts = Counter(row["status"] for row in rows)
    return dict(at=now.isoformat(), revision=revision, routes=len(rows),
                replay=replay_status(db),
                observation_gaps=coverage_gaps(db),
                historical_finished=sum(row["history_completed"] for row in rows),
                revision_finished=len(rows)-counts["incomplete"], status=dict(counts),
                oldest_page=min((r["oldest"] for r in rows if r["oldest"]), default=None),
                routes_with_local_rating=sum(bool(r["rating_local_pages"]) for r in rows),
                items=[r for r in rows if show_all or r["next_required"] or not r["history_completed"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path(__file__).resolve().parents[1]/"private"/"avito")
    parser.add_argument("--all", action="store_true", help="Include routes completed in both reports")
    args = parser.parse_args()
    print(json.dumps(audit(args.home, args.all), indent=2))
