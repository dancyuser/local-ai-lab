"""Read-only audit of actual reads and pending deadlines in a frozen catalog."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import argparse
import json
import sqlite3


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
        for table,ids,key in (("details",saved,"saved"),("read_failures",failed,"failed")):
            for lid,at in db.execute(f"SELECT id,at FROM {table} WHERE run=?",(run,)):
                if start<datetime.fromisoformat(at)<=now:
                    counts[key]+=1
                    ids.add(lid)
        if not counts and datetime.fromisoformat(started)<start:
            continue
        log=json.loads(coverage or "{}")
        runs.append(dict(run=run,status=status,after_snapshot=counts,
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
