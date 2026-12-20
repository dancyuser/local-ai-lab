"""Read-only audit of actual reads and pending deadlines in a frozen catalog."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import argparse
import json
import sqlite3


def verify_run(log,totals):
    """Validate full-run, per-slot counters against persisted observations, never planned reads."""
    modes=log.get("_queue_modes",{})
    outcomes=log.get("_adaptive_reads") or {}
    if not outcomes:
        return dict(consistent=None,verified_intervals=[])
    actual=Counter()
    slots=Counter()
    for slot,windows in outcomes.items():
        for counts in windows.values():
            actual.update(counts)
            slots[slot]+=sum(counts.values())
    consistent=slots==Counter(modes) and actual==Counter(totals)
    intervals=[hours for hours in (18,22)
               if consistent and outcomes.get("adaptive",{}).get(str(hours),{}).get("saved",0)>0]
    return dict(consistent=consistent,verified_intervals=intervals)


def report(db, baseline, now):
    start=datetime.fromisoformat(baseline["at"])
    if start>now:
        raise ValueError("Future snapshot")
    rows={r["id"]:r for r in baseline["rows"]}
    if len(rows)!=len(baseline["rows"]):
        raise ValueError("Duplicate IDs")
    due={lid for lid,r in rows.items() if r["adaptive"]["due"]}
    overdue={lid for lid,r in rows.items() if r["tier"]=="reread"}
    saved=set()
    failed=set()
    runs=[]
    for run,started,status,coverage in db.execute(
            "SELECT run,started,status,coverage FROM scans ORDER BY run"):
        if datetime.fromisoformat(started)>now:
            continue
        counts=Counter()
        totals=Counter()
        cohort=set()
        last=None
        for table,ids,key in (("details",saved,"saved"),("read_failures",failed,"failed")):
            for lid,at in db.execute(f"SELECT id,at FROM {table} WHERE run=?",(run,)):
                stamp=datetime.fromisoformat(at)
                if stamp>now:
                    continue
                totals[key]+=1
                if last is None or stamp>last:
                    last=stamp
                if start<stamp:
                    if key=="saved" and lid in rows:
                        cohort.add(lid)
                    counts[key]+=1
                    ids.add(lid)
        if not counts and datetime.fromisoformat(started)<start:
            continue
        log=json.loads(coverage or "{}")
        runs.append(dict(run=run,status=status,started=started,after_snapshot=counts,
                         snapshot_ids_saved=len(cohort),
                         last_observation=last.isoformat() if last else None,
                         full_run_totals=totals,full_run_check=verify_run(log,totals),
                         full_run_adaptive_attempts=log.get("_queue_modes",{}).get("adaptive",0),
                         full_run_outcomes=log.get("_adaptive_reads",{}).get("adaptive")))
    return dict(snapshot=baseline["at"],at=now.isoformat(),total=len(rows),
                read_again=len(saved & rows.keys()),due=len(due),due_read=len(saved & due),
                due_failed_only=len((failed-saved)&due),due_pending=len(due-saved-failed),
                reread=len(overdue),reread_saved=len(overdue & saved),
                due_read_by_priority=Counter(rows[lid]["adaptive"]["priority"] for lid in due & saved),
                runs=runs)


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]/"private"/"avito"
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog",type=Path)
    parser.add_argument("--db",type=Path,default=root/"market.sqlite")
    args=parser.parse_args()
    baseline=json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    with closing(sqlite3.connect(args.db.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        print(json.dumps(report(db,baseline,datetime.now(timezone.utc)),indent=2))
