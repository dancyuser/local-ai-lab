"""Replay retained public card fields through local filters, with no network access."""
from collections import Counter
from pathlib import Path
import argparse
import json
from urllib.parse import parse_qsl,urlsplit

import avito_hourly as a


def replay(db, run, current, apply=False):
    plan = db.execute("SELECT config FROM plans WHERE run=?", (run,)).fetchone()
    if not plan:
        raise ValueError("No retained search plan")
    original = json.loads(plan[0])
    if original.get("stream"):
        raise ValueError("Stream searches already classify each ID across all groups")
    groups = {g["id"]:g for g in current["groups"]}
    stats = {}
    pages = db.execute("SELECT * FROM pages WHERE run=? ORDER BY at", (run,)).fetchall()
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS rechecks(
            run INTEGER,target TEXT,id TEXT,recovered_at TEXT, reason TEXT,
            PRIMARY KEY(run,target,id))""")
        for row in pages:
            k = row["target"]
            if k not in groups:
                continue
            then = json.loads(row["config"])
            now = dict(then)
            # Never alter the original region, search terms, bounds, or native filters.
            for field in ("title_pattern","exclude"):
                if field in groups[k]:
                    now[field] = groups[k][field]
            missing = set(json.loads(row["missing"]))
            if missing-{"pmax","pmin","s","q"} or ("q" in missing and not now.get("title_pattern")):
                continue
            bounds = {k:v for k,v in parse_qsl(urlsplit(a.search(original,then,row["page"])).query)
                      if k in ("pmin","pmax")}
            counts = stats.setdefault(k,Counter())
            for raw in json.loads(row["rows_json"]):
                reasons = []
                try:
                    item = a.card(raw, now, original, reasons)
                except ValueError:
                    counts["invalid"] += 1
                    continue
                if not item:
                    counts[reasons[0]] += 1
                    continue
                if not a.price_matches(item["price"],bounds):
                    counts["price"] += 1
                    continue
                lid = item["id"]
                if db.execute("SELECT 1 FROM seen WHERE run=? AND target=? AND id=?",(run,k,lid)).fetchone():
                    counts["saved"] += 1
                    continue
                item["bounds"] = bounds
                item["recovered"] = True
                counts["recovered"] += 1
                if apply:
                    db.execute("INSERT INTO seen VALUES(?,?,?,?,?,?)",(run,k,lid,row["at"],item["price"],a.dump(item)))
                    db.execute("INSERT INTO rechecks VALUES(?,?,?,?,?)",(run,k,lid,a.now(),"local parser update"))
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=int)
    parser.add_argument("--apply",action="store_true")
    args = parser.parse_args()
    db = a.database(a.HOME/"market.sqlite")
    cfg = json.loads((a.HOME/"config.json").read_text(encoding="utf-8-sig"))
    result = replay(db,args.run,cfg,args.apply)
    print(a.dump(result))
    if args.apply:
        a.report(db)
        a.stage(db)
