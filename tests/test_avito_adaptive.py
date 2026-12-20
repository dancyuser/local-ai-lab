import sys
import unittest
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))

import avito_adaptive as adaptive
import avito_queue
import avito_hourly
import avito_stream
import avito_rotation
import avito_flow

NOW=datetime(2026,12,19,21,tzinfo=timezone.utc)


def at(hours):
    return (NOW-timedelta(hours=hours)).isoformat()


def row(age=20, **kw):
    return dict(dict(status="в выдаче",last_seen=at(1),detail_at=at(age),
                     matched=True,target="3090-24",category="gpu"),**kw)


class Adaptive(unittest.TestCase):
    def test_schedule(self):
        for tier,hours in (("strict",18),("promising",22),("review",24),("lot",48),("multi",48),("excluded",168)):
            self.assertTrue(adaptive.plan(row(hours),tier,NOW)["due"])
            self.assertFalse(adaptive.plan(row(hours-1),tier,NOW)["due"])
        expired=adaptive.plan(row(30,offer_facts=dict(condition="working",composition="product")),"reread",NOW)
        self.assertEqual(expired["priority"],1)
        self.assertTrue(expired["due"])

    def test_changes(self):
        self.assertEqual(adaptive.plan(row(price_changed_at=at(2)),"reread",NOW)["priority"],0)
        self.assertEqual(adaptive.plan(row(pending=True),"reread",NOW)["priority"],0)
        self.assertFalse(adaptive.plan(row(last_seen=at(26)),"reread",NOW)["due"])
        self.assertFalse(adaptive.plan(row(pending=True),"archive",NOW)["due"])

    def test_memory_and_live_hints(self):
        db=avito_hourly.database(":memory:")
        self.addCleanup(db.close)
        avito_stream.setup(db)
        avito_flow.prepare(db,[],1,{})
        avito_rotation.setup(db)
        for lid,age in (("strict",20),("daily",28),("oldest",200),("new",0),("missed",21)):
            raw=json.dumps(dict(title="RTX 3090 24GB",price="40 000 ₽"))
            db.execute("INSERT INTO inbox VALUES(?,?,?,?,?,?,?)",
                       (lid,raw,at(1),"3090-24",1,NOW.timestamp()-age*3600 if age else 0,0))
            db.execute("INSERT INTO qualified VALUES(?,?,?)",(lid,"spb",at(age)))
            db.execute("INSERT INTO lanes(id,category,target) VALUES(?,?,?)",(lid,"gpu","3090-24"))
            db.execute("INSERT INTO presence VALUES(?,?,?,?,?)",(lid,"3090-24",0,at(1),int(lid=="missed")))
        def pick(conn,slot,count=1):
            return [r["id"] for r in avito_queue.schedule(conn,5,slot,count,NOW.timestamp())]
        hints={lid:("RTX 3090 24GB",40000,18) for lid in ("strict","missed")}
        with patch.object(avito_queue,"catalog_hints",return_value=hints) as lookup:
            self.assertEqual(pick(db,2),["oldest"])
            lookup.assert_not_called()
            # Simulate the file-backed database path without any real file I/O.
            class Live:
                def execute(self,sql,*args):
                    if sql=="PRAGMA database_list":
                        return db.execute("SELECT 0,'main','test/market.sqlite'")
                    return db.execute(sql,*args)
            self.assertEqual(pick(Live(),0),["new"])
            new=avito_queue.schedule(Live(),5,0,1,NOW.timestamp())[0]
            self.assertEqual((new["interval_hours"],new["deadline"]),(0,NOW.timestamp()-3600))
            self.assertEqual(pick(Live(),2),["strict"])
            self.assertEqual(pick(Live(),19),["oldest"])
            self.assertCountEqual(pick(Live(),2,9),["new","strict","daily","oldest"])
            db.execute("CREATE TABLE IF NOT EXISTS offer_prices(id TEXT,at TEXT,price INTEGER,PRIMARY KEY(id,at))")
            for age,price in ((48,41000),(1,40000)):
                db.execute("INSERT INTO offer_prices VALUES(?,?,?)",("daily",at(age),price))
            hints["oldest"]=("RTX 3090 24GB",40000,22)
            self.assertEqual(pick(Live(),2),["strict"])
            self.assertEqual(pick(Live(),12),["oldest"])
            for phase in (6,8,17):
                self.assertEqual(pick(Live(),phase),["daily"])
            hints["strict"]=("RTX 3090 24GB",39000,18)
            self.assertNotIn("strict",pick(Live(),2,9))
