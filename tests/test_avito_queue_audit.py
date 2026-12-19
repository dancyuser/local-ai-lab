import sys
from collections import Counter
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_queue_audit import group, simulate


class QueueAuditTests(unittest.TestCase):
    def test_full_cycle(self):
        rows = [dict(failed=kind == "review", refresh=kind == "refresh",
                     category="bundle" if kind == "bundle" else "cpu",
                     stale=kind == "backlog", stamp=1, since=i)
                for kind in ("review", "refresh", "bundle", "backlog", "fresh")
                for i in range(10)]
        jobs, fallback = simulate(rows, 10, 20, 5)
        self.assertEqual(Counter(group(r, 10) for r in jobs),
                         dict(fresh=7, bundle=5, refresh=4, backlog=3, review=1))
        self.assertFalse(fallback)
        self.assertEqual(len(rows), 50)

    def test_empty_groups_reassign_to_oldest(self):
        rows = [dict(failed=False, refresh=False, category="other", stale=False,
                     stamp=1, since=i) for i in (2, 1)]
        jobs, fallback = simulate(rows, 10, 10, 0)
        self.assertEqual([r["since"] for r in jobs], [1, 2])
        self.assertEqual(fallback, dict(fresh=1, bundle=1))
import json
from datetime import datetime, timezone
from avito_hourly import database
import avito_stream as stream
import avito_flow as flow
import avito_rotation as rotation
from avito_queue import schedule


class RecheckTests(unittest.TestCase):
    now=1800000000

    def stamp(self, age):
        return datetime.fromtimestamp(self.now-age,timezone.utc).isoformat()

    def setUp(self):
        self.db=database(":memory:")
        self.addCleanup(self.db.close)
        stream.setup(self.db)
        flow.prepare(self.db,[],1,{})
        rotation.setup(self.db)

    def add(self,lid,age=90000,misses=0,seen=10,target="3060-12"):
        raw=json.dumps(dict(title="RTX 3060 12 GB",price="36000"))
        self.db.execute("INSERT INTO inbox VALUES(?,?,?,?,?,?,?)",
                        (lid,raw,self.stamp(seen),target,1,self.now-age if age else 0,0))
        self.db.execute("INSERT INTO qualified VALUES(?,?,?)",(lid,"spb",self.stamp(age)))
        self.db.execute("INSERT INTO lanes(id,category,target) VALUES(?,?,?)",(lid,"gpu",target))
        self.db.execute("INSERT INTO presence VALUES(?,?,?,?,?)",(lid,target,0,self.stamp(seen),misses))

    def pick(self,pos,width=1):
        return schedule(self.db,2,pos,width,self.now)

    def test_rotation(self):
        self.add("missed",misses=1)
        self.add("old",seen=87000)
        self.add("recent",age=300)
        self.add("daily")
        self.add("weekly",age=8*86400,target="gpu-other")
        self.add("early",age=3*86400,target="gpu-other")
        self.add("unavailable")
        self.db.execute("INSERT INTO read_failures VALUES(?,?,?,?)",(1,self.stamp(4),"unavailable","listing unavailable"))
        self.add("new",age=0)
        self.assertEqual(self.pick(19)[0]["id"],"weekly")
        self.assertEqual(self.pick(0)[0]["id"],"new")
        self.assertEqual(sorted(x["id"] for x in self.pick(19,10)),["daily","new","weekly"])

    def test_changed_and_no_repeat(self):
        self.add("new",age=0)
        self.add("changed",age=0)
        self.db.executemany("INSERT INTO offer_prices VALUES(?,?,?)",
                            [("changed",self.stamp(1000),38000),("changed",self.stamp(10),36000)])
        self.assertEqual(self.pick(6)[0]["slot"],"changed")
        self.db.execute("INSERT INTO details VALUES(?,?,?,?)",(2,"changed",self.stamp(20),"{}"))
        self.assertEqual([r["id"] for r in self.pick(6,2)],["new"])
