"""Preserve scoped search observations separately from the latest per-run card."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from avito_hourly import card, dump

SCHEMA = """CREATE TABLE IF NOT EXISTS search_observations(
    id TEXT NOT NULL, at TEXT NOT NULL, price INTEGER NOT NULL,
    title TEXT NOT NULL, city TEXT NOT NULL, target TEXT NOT NULL,
    rf INTEGER NOT NULL, run INTEGER NOT NULL, page INTEGER NOT NULL,
    PRIMARY KEY(id,at,price,target,rf,page)) WITHOUT ROWID"""
INSERT = "INSERT OR IGNORE INTO search_observations VALUES(?,?,?,?,?,?,?,?,?)"
PARSER_REVISION = 2
AUDIT = """CREATE TABLE IF NOT EXISTS search_replay_audit(
    run INTEGER, target TEXT, page INTEGER, at TEXT, revision INTEGER,
    filter_version INTEGER, complete INTEGER, counts TEXT NOT NULL,
    PRIMARY KEY(run,target,page,at,revision)) WITHOUT ROWID"""
RECEIPT = "INSERT OR REPLACE INTO search_replay_audit VALUES(?,?,?,?,?,?,?,?)"


def _page_key(run, target, page, at):
    try:
        stamp = datetime.fromisoformat(at.replace("Z","+00:00"))
    except (ValueError, TypeError, AttributeError):
        return None
    if stamp.tzinfo is None:
        return None
    return run, target, page, stamp.astimezone(timezone.utc)


def _verified(db, location=None):
    """Use signed page numbers as in pages. Match the accepted visit, not just the route."""
    query = """SELECT run,target,CASE WHEN rf THEN -page ELSE page END,
                      coalesce(json_extract(report,'$.event_at'),at), json_extract(report,'$.version')
               FROM filter_checks WHERE json_valid(report)
                 AND json_extract(report,'$.accepted')=1
                 AND json_extract(report,'$.evidence.f') IN ('control','local')"""
    if location:
        query += " AND run=? AND target=? AND rf=? AND page=?"
    verified = {}
    for run,target,page,at,version in db.execute(query+" ORDER BY rowid",location or ()):
        key = _page_key(run,target,page,at)
        if key:
            verified[key] = version
    return verified


def _missing(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    verified = _verified(db) if "filter_checks" in tables else {}
    missing = set(verified)
    for table,query in (
        ("pages","SELECT run,target,page,at FROM pages"),
        ("search_observations","SELECT DISTINCT run,target,CASE WHEN rf THEN -page ELSE page END,at FROM search_observations"),
        ("search_replay_audit","SELECT run,target,page,at FROM search_replay_audit WHERE complete=1"),
    ):
        if table in tables and missing:
            missing.difference_update(_page_key(*row) for row in db.execute(query))
    sizes = {}
    if "page_events" in tables and missing:
        for run,target,page,at,size in db.execute("""
               SELECT run,target,CASE WHEN rf THEN -requested ELSE requested END,at,rows
               FROM page_events WHERE rows IS NOT NULL"""):
            key = _page_key(run,target,page,at)
            if key in missing:
                sizes[key] = max(sizes.get(key,0),size)
    return verified, {key:sizes.get(key) for key in missing if sizes.get(key) != 0}


def coverage_gaps(db):
    """No retained page, observation or complete parse receipt. The raw row count is not lost prices."""
    verified, missing = _missing(db)
    return dict(verified_pages=len(verified), missing_pages=len(missing),
                missing_rows=sum(n or 0 for n in missing.values()),
                unknown_size_pages=sum(n is None for n in missing.values()))


def _matches_visit(db, key, signature, n, missing):
    run,target,page,_ = key
    matches = []
    for at,sig,rows,raw in db.execute("""
            SELECT at,signature,rows,missing FROM page_events
            WHERE run=? AND target=? AND rf=? AND requested=?
              AND actual=requested AND state NOT IN ('gap','error')""",
            (run,target,int(page<0),abs(page))):
        if _page_key(run,target,page,at) == key:
            matches.append((sig,rows,json.loads(raw)))
    return matches == [(signature,n,missing)]


def recover_from_archive(db, path):
    """Fill missing visits only on a temporary analysis copy. Never mutate either source."""
    if db.execute("PRAGMA database_list").fetchone()[2]:
        raise ValueError("Archive recovery requires a temporary database")
    result = dict(added=0,verified=0)
    path = Path(path)
    if not path.is_file():
        return result
    verified, gaps = _missing(db)
    if not gaps or not db.execute("SELECT 1 FROM sqlite_master WHERE name='page_events'").fetchone():
        return result
    db.execute(SCHEMA)
    db.execute(AUDIT)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as archive:
        archive.execute("BEGIN")
        tables = {r[0] for r in archive.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"pages","filter_checks","page_events"} <= tables:
            return result
        confirmed = _verified(archive)
        for key in sorted(gaps.keys() & confirmed.keys()):
            if verified[key] != confirmed[key]:
                continue
            run,target,page,_ = key
            source = archive.execute("""SELECT at,missing,rows_json FROM pages
                WHERE run=? AND target=? AND page=?""",(run,target,page)).fetchone()
            if not source or _page_key(run,target,page,source[0]) != key:
                continue
            at,raw_missing,raw_rows = source
            try:
                rows,missing = json.loads(raw_rows),json.loads(raw_missing)
                if not isinstance(rows,list) or not isinstance(missing,list):
                    continue
                # Same listing-ID signature as avito_stream, supplemented by count and filter state.
                ids = sorted({r["url"].rsplit("_",1)[-1] for r in rows})
                signature = hashlib.sha256(dump(ids).encode()).hexdigest()
                if not all(_matches_visit(conn,key,signature,len(rows),missing) for conn in (db,archive)):
                    continue
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            counts = Counter()
            records = list(rows_for_page(run,target,page,at,rows,missing,counts))
            if counts["parse_errors"]:
                continue
            before = db.total_changes
            db.executemany(INSERT,records)
            result["added"] += db.total_changes - before
            db.execute(RECEIPT,(run,target,page,at,PARSER_REVISION,verified[key],1,json.dumps(counts)))
            result["verified"] += 1
    return result


def rows_for_page(run, target, page, at, rows, missing, counts=None):
    from avito_flow import accepts
    if counts is None:
        counts = Counter()
    for raw in rows:
        counts["rows"] += 1
        try:
            if not raw.get("url") or not raw.get("title"):
                counts["parse_errors"] += 1
                continue
            if not accepts(raw, page < 0, missing):
                counts["scope"] += 1
                continue
            if type(raw.get("price")) is int:
                raw = dict(raw, price=str(raw["price"]))
            item = card(raw, {"city_slug": None})
            if not item:
                counts["rejected"] += 1
                continue
            if not 4.7 <= (item.get("rating") or 0) <= 5:
                counts["rating_unknown" if item.get("rating") is None else "rating_low"] += 1
                continue
            price = item.get("price")
            if type(price) is not int or not 0 < price <= 150000:
                counts["price_unknown" if price is None else "price_range"] += 1
                continue
            city = urlsplit(item["url"]).path.split("/")[1]
            counts["accepted"] += 1
            yield item["id"], at, price, item["title"], city, target, int(page < 0), run, abs(page)
        except (ValueError, TypeError, AttributeError, IndexError, KeyError):
            counts["parse_errors"] += 1


def archive_page(db, run, target, page, at, rows, missing):
    counts = Counter()
    db.executemany(INSERT, rows_for_page(run, target, page, at, rows, missing, counts))
    # Pages can be replaced within a run. Preserve why even a zero-result visit
    # yielded no observations before the next backfill. Keep caller's transaction.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='filter_checks'").fetchone():
        verified = _verified(db,(run,target,int(page<0),abs(page)))
        key = _page_key(run,target,page,at)
        if key in verified:
            db.execute(AUDIT)
            db.execute(RECEIPT,(run,target,page,at,PARSER_REVISION,verified[key],
                                int(not counts["parse_errors"]),json.dumps(counts)))


def backfill(db):
    """Replay verified pages before retention cleanup, retrying partial pages.

    Old search_replay markers cannot certify error-free parsing. Recheck each
    retained page once per parser revision. Parse outside the write transaction.
    """
    db.execute(SCHEMA)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='filter_checks'").fetchone() is None:
        return 0
    db.execute("CREATE INDEX IF NOT EXISTS replay_filter_lookup ON filter_checks(run,target,rf,page,at)")
    db.execute(AUDIT)
    verified = _verified(db)
    added = 0
    after = 0
    while True:
        pages = db.execute("""
            SELECT p.rowid,p.run,p.target,p.page,p.at,p.missing,p.rows_json
            FROM pages p
            WHERE p.rowid>? AND NOT EXISTS (SELECT 1 FROM search_replay_audit done
              WHERE done.run=p.run AND done.target=p.target AND done.page=p.page
              AND done.at=p.at AND done.revision=? AND done.complete=1)
            ORDER BY p.rowid LIMIT 25""", (after,PARSER_REVISION)).fetchall()
        if not pages:
            break
        after = pages[-1][0]
        records, done = [], []
        for _, run, target, page, at, missing, rows in pages:
            key = _page_key(run,target,page,at)
            if key not in verified:
                continue
            version = verified[key]
            counts = Counter()
            try:
                rows, missing = json.loads(rows), json.loads(missing)
                if not isinstance(rows,list) or not isinstance(missing,list):
                    raise ValueError("invalid page")
            except (ValueError, TypeError):
                counts["page_errors"] += 1
            else:
                records.extend(rows_for_page(run,target,page,at,rows,missing,counts))
            complete = not (counts["parse_errors"] or counts["page_errors"])
            done.append((run,target,page,at,PARSER_REVISION,version,int(complete),json.dumps(counts)))
        with db:
            before = db.total_changes
            db.executemany(INSERT, records)
            added += db.total_changes - before
            db.executemany(RECEIPT,done)
    return added


def replay_status(db):
    counts = Counter()
    pages = pending = expired = 0
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='search_replay_audit'").fetchone():
        for complete, retained, raw in db.execute("""
            SELECT a.complete, p.rowid IS NOT NULL, a.counts FROM search_replay_audit a
            LEFT JOIN pages p ON p.run=a.run AND p.target=a.target AND p.page=a.page AND p.at=a.at
            WHERE a.revision=?""", (PARSER_REVISION,)):
            pages += 1
            pending += not complete and retained
            expired += not complete and not retained
            counts.update(json.loads(raw))
    return dict(revision=PARSER_REVISION, checked_pages=pages, retry_pages=pending,
                unavailable_pages=expired, counts=dict(counts))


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
            print("Replay", replay_status(db))
            print("Coverage", coverage_gaps(db))
            print(tuple(db.execute("SELECT count(*),count(distinct id),count(distinct target) FROM search_observations").fetchone()))
