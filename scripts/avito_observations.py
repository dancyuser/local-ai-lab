"""Preserve scoped search observations separately from the latest per-run card."""
from contextlib import closing
import json
import sqlite3
from urllib.parse import urlsplit

from avito_hourly import card

SCHEMA = """CREATE TABLE IF NOT EXISTS search_observations(
    id TEXT NOT NULL, at TEXT NOT NULL, price INTEGER NOT NULL,
    title TEXT NOT NULL, city TEXT NOT NULL, target TEXT NOT NULL,
    rf INTEGER NOT NULL, run INTEGER NOT NULL, page INTEGER NOT NULL,
    PRIMARY KEY(id,at,price,target,rf,page)) WITHOUT ROWID"""
INSERT = "INSERT OR IGNORE INTO search_observations VALUES(?,?,?,?,?,?,?,?,?)"


def rows_for_page(run, target, page, at, rows, missing):
    from avito_flow import accepts
    for raw in rows:
        try:
            if not accepts(raw, page < 0, missing):
                continue
            item = card(raw, {"city_slug": None})
            if not item or not 4.7 <= (item.get("rating") or 0) <= 5:
                continue
            price = item.get("price")
            if type(price) is not int or not 0 < price <= 150000:
                continue
            city = urlsplit(item["url"]).path.split("/")[1]
            yield item["id"], at, price, item["title"], city, target, int(page < 0), run, abs(page)
        except (ValueError, TypeError, AttributeError):
            continue


def archive_page(db, run, target, page, at, rows, missing):
    db.executemany(INSERT, rows_for_page(run, target, page, at, rows, missing))


def backfill(db):
    """Run before retention cleanup. Never hold a live cursor during page parsing."""
    db.execute(SCHEMA)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='filter_checks'").fetchone() is None:
        return 0
    db.execute("CREATE INDEX IF NOT EXISTS replay_filter_lookup ON filter_checks(run,target,rf,page,at)")
    db.execute("CREATE TABLE IF NOT EXISTS search_replay(page_id INTEGER, at TEXT, PRIMARY KEY(page_id,at))")
    pages = db.execute("""
        SELECT p.rowid,p.run,p.target,p.page,p.at,p.missing,p.rows_json FROM pages p
        WHERE NOT EXISTS (SELECT 1 FROM search_replay done WHERE done.page_id=p.rowid AND done.at=p.at)
        AND EXISTS (SELECT 1 FROM filter_checks f WHERE f.run=p.run AND f.target=p.target
            AND coalesce(json_extract(f.report,'$.event_at'),f.at)=p.at AND f.rf=(p.page<0) AND f.page=abs(p.page)
            AND json_extract(f.report,'$.accepted')=1
            AND json_extract(f.report,'$.evidence.f') IN ('control','local'))
        ORDER BY p.rowid""").fetchall()
    added = 0
    for start in range(0,len(pages),25):
        records, done = [], []
        for key, run, target, page, at, missing, rows in pages[start:start+25]:
            records.extend(rows_for_page(run,target,page,at,json.loads(rows),json.loads(missing)))
            done.append((key,at))
        with db:
            before = db.total_changes
            db.executemany(INSERT, records)
            added += db.total_changes - before
            db.executemany("INSERT OR IGNORE INTO search_replay VALUES(?,?)",done)
    return added


if __name__ == "__main__":
    import argparse
    from avito_market_history import DEFAULT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Persist recovered observations in local SQLite")
    args = parser.parse_args()
    with closing(sqlite3.connect(DEFAULT.as_uri()+("?mode=rw" if args.apply else "?mode=ro"),uri=True,timeout=60)) as live:
        with closing(sqlite3.connect("")) as copy:
            if not args.apply:
                live.backup(copy, pages=128)
            db = live if args.apply else copy
            print("Recovered", backfill(db), "second pass", backfill(db))
            print(tuple(db.execute("SELECT count(*),count(distinct id),count(distinct target) FROM search_observations").fetchone()))
