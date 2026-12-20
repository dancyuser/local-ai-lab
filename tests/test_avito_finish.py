import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_hourly import request_finish
from avito_stream import finish_requested, register_control


class FinishTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE scans(run INTEGER PRIMARY KEY,status TEXT);
            CREATE TABLE scan_owner(run INTEGER PRIMARY KEY,token TEXT);
            INSERT INTO scans VALUES(1,'running'),(2,'running');
            INSERT INTO scan_owner VALUES(1,'a'),(2,'b');
        """)
        self.browser=SimpleNamespace(control_owner="b",pending={},cached={})

    def test_scope(self):
        db=self.db
        self.assertFalse(request_finish(db,2))
        register_control(db,1,"a")
        register_control(db,2,"b")
        self.assertFalse(request_finish(db,1))
        self.assertFalse(request_finish(db,3))
        db.execute("UPDATE scans SET status='manual' WHERE run=2")
        self.assertFalse(request_finish(db,2))
        db.execute("UPDATE scans SET status='running' WHERE run=2")
        self.assertTrue(request_finish(db,2))
        db.execute("UPDATE scan_owner SET token='c' WHERE run=2")
        self.assertFalse(finish_requested(db,2,self.browser,{}))
        self.assertFalse(request_finish(db,2))
        register_control(db,2,"c")
        self.browser.control_owner="c"
        self.assertFalse(finish_requested(db,2,self.browser,{}))

    def test_safe_boundary(self):
        register_control(self.db,2,"b")
        self.assertTrue(request_finish(self.db,2))
        log={}
        for field in (self.browser.pending,self.browser.cached):
            field["url"]="test"
            self.assertFalse(finish_requested(self.db,2,self.browser,log))
            field.clear()
            self.assertFalse(log)
        self.assertTrue(finish_requested(self.db,2,self.browser,log))
        self.assertIn("accepted",log["_early_finish"])
