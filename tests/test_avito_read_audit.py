import json
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_adaptive import record_outcome
from avito_read_audit import report


class Reads(unittest.TestCase):
    def test_executed_slots_and_unique_reads_after_snapshot(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE scans(run,started,status,coverage);
            CREATE TABLE details(run,id,at);
            CREATE TABLE read_failures(run,id,at);
        """)
        log={"_queue_modes":{"adaptive":2}}
        for slot,saved in (("adaptive",True),("adaptive",False),("fresh",True)):
            record_outcome(log,dict(slot=slot,interval_hours=22),saved)
        def at(day):
            return f"2026-12-{day}T00:00:00+00:00"
        db.execute("INSERT INTO scans VALUES(1,?,?,?)",(at(10),"running",json.dumps(log)))
        for lid,day in (("a",12),("b",11),("c",15),("x",12)):
            db.execute("INSERT INTO details VALUES(1,?,?)",(lid,at(day)))
        for lid in ("a","b"):
            db.execute("INSERT INTO read_failures VALUES(1,?,?)",(lid,at(12)))
        baseline=dict(at=at(11),rows=[dict(id=i,tier="reread",adaptive=dict(due=True,priority=1))
                                     for i in "abc"])
        result=report(db,baseline,datetime(2026,12,13,tzinfo=timezone.utc))
        self.assertEqual(result["runs"][0]["full_run_outcomes"],{"22":{"saved":1,"failed":1}})
        self.assertEqual(result["due_read"],1)
        self.assertEqual(result["due_failed_only"],1)
        self.assertEqual(result["due_pending"],1)
        self.assertEqual(result["read_again"],1)
