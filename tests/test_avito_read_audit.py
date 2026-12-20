import json
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_adaptive import record_outcome
from avito_read_audit import report,verify_run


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

        self.assertEqual(result["runs"][0]["snapshot_ids_saved"],1)
        self.assertEqual(result["runs"][0]["last_observation"],at(12))
        self.assertFalse(result["runs"][0]["full_run_check"]["consistent"])

    def test_validate_adaptive_intervals(self):
        log={"_queue_modes":{"adaptive":4,"refresh":1}}
        for slot,hours,ok in (("adaptive",0,True),("adaptive",18,True),("adaptive",22,False),
                              ("adaptive",22,True),("refresh",22,True)):
            record_outcome(log,dict(slot=slot,interval_hours=hours),ok)
        self.assertIsNone(verify_run({}, {})["consistent"])
        self.assertEqual(verify_run(log,dict(saved=4,failed=1))["verified_intervals"],[18,22])
        self.assertFalse(verify_run(log,dict(saved=5,failed=0))["consistent"])
        log["_queue_modes"]["adaptive"]=3
        self.assertEqual(verify_run(log,dict(saved=4,failed=1))["verified_intervals"],[])
        del log["_adaptive_reads"]["adaptive"]["22"]
        log["_queue_modes"]["adaptive"]=2
        self.assertEqual(verify_run(log,dict(saved=3))["verified_intervals"],[18])
