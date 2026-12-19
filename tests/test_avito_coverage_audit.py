import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_coverage_audit import route


class CoverageAuditTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        self.item = dict(target="test", rf=0, next=2, duplicate=False, beyond=[],
                         chain=[dict(at="2026-01-01T23:00:00+00:00", state="probe", rating="control")])

    def test_old_success_does_not_hide_probe(self):
        row = route(self.item, dict(completed=2, revisited=True, blocked=2), self.now)
        self.assertTrue(row["history_completed"])
        self.assertEqual(row["reason"], "probe_unresolved")
        self.assertEqual(row["status"], "incomplete")
        self.assertEqual(row["next_required"], 2)

    def test_older_tail_and_local_rating(self):
        self.item["next"] = 0
        self.item["chain"][0]["state"] = "next"
        tail = dict(at="2026-01-01T21:00:00+00:00", state="no-next", rating="local")
        self.item["chain"].append(tail)
        row = route(self.item, {}, self.now)
        self.assertEqual(row["oldest_age_hours"], 3)
        self.assertEqual(row["rating_local_pages"], 1)
        self.assertEqual(row["status"], "inferred")
        tail["state"] = "last"
        self.assertEqual(route(self.item, {}, self.now)["status"], "explicit")

    def test_missing_and_duplicate(self):
        self.item.update(next=1, chain=[], beyond=[2])
        row = route(self.item, {}, self.now)
        self.assertIsNone(row["oldest_age_hours"])
        self.assertEqual(row["reason"], "gap_before_verified_pages")
        self.item.update(duplicate=True, beyond=[])
        self.assertEqual(route(self.item, {}, self.now)["reason"], "duplicate_page")

    def test_restart_invalidates_old_filtered_pages_before_and_after_new_head(self):
        import sqlite3
        import json
        from unittest.mock import patch
        import avito_flow as flow
        import avito_sweep as sweep
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE page_restarts(target,rf,after_event);
            CREATE TABLE page_events(run,at,target,rf,requested,actual,pager,state,signature,rows,last);
            CREATE TABLE recoveries(run,target,rf,n,previous,pager,result);
            CREATE TABLE filter_checks(run,at,target,rf,page,report);
        """)
        cfg = dict(groups=[dict(id="test")], audit_revision=5)
        def add(run, n, state):
            stamp = f"2026-01-01T00:0{run}:0{n}+00:00"
            proof = dict(version=5, path="/x", evidence=dict(q="control",pmax="control",f="control",s="url"),
                         accepted=True, actual=n, state=state, rows=2, counts=dict(passed=2),
                         controls=dict(q=True,pmax=True,f=True))
            db.execute("INSERT INTO filter_checks VALUES(?,?,'test',0,?,?)",(run,stamp,n,json.dumps(proof)))
            db.execute("INSERT INTO page_events VALUES(?,?,'test',0,?,?,'link',?,?,2,2)",
                       (run,stamp,n,n,state,str(n)))
        add(1,1,"next")
        add(1,2,"last")
        saved = {}
        with patch("avito_stream.query",return_value={"url":"https://example.org/x"}), patch.object(
                sweep.a,"write",side_effect=saved.__setitem__):
            self.assertEqual(sweep.report(db,cfg)["finished"],1)
            db.execute("INSERT INTO page_restarts VALUES('test',0,2)")
            self.assertFalse(flow.coverage(db)["test",0]["completed"])
            self.assertEqual(sweep.report(db,cfg)["pages"],0)
            add(2,1,"next")
            self.assertFalse(flow.coverage(db)["test",0]["completed"])
            self.assertEqual(sweep.report(db,cfg)["finished"],0)
            report = json.loads(saved["coverage-audit.json"])
            self.assertEqual(report["historical_finished"],1)
            self.assertEqual(report["items"][0]["next_required"],2)
            add(2,2,"last")
            self.assertEqual(sweep.report(db,cfg)["status"],{"explicit":1,"incomplete":1})
            self.assertEqual(flow.coverage(db)["test",0]["completed"],2)
