from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_flow as flow
import avito_hourly as a
import avito_queue as queue
import avito_rotation as rotation
import avito_route_evidence as evidence
import avito_stream as stream


class EvidenceTests(unittest.TestCase):
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    group = {"id":"kc3000-1","category":"ssd","enabled":True}

    def setUp(self):
        self.db = a.database(":memory:")
        self.addCleanup(self.db.close)
        stream.setup(self.db)
        flow.prepare(self.db, [self.group], 1, {})
        rotation.setup(self.db)

    def test_audit(self):
        stamp = self.now.isoformat()
        url = stream.query(self.group,False)["url"]
        path = urlsplit(url).path.split("-ASg")[0]
        proof = dict(version=5, path=path, accepted=True, actual=1, state="next",
                     evidence=dict(q="url",pmax="url",f="control",s="url"),
                     controls=dict(f=True), rows=3, counts=dict(passed=2,low=1))
        self.db.execute("INSERT INTO filter_checks VALUES(1,?,'kc3000-1',0,1,1,?)",(stamp,a.dump(proof)))
        def audit():
            return evidence.audit(self.db, [self.group], 5, self.now)
        self.assertFalse(audit()[0]["head"])
        self.db.execute("INSERT INTO page_events VALUES(1,?,'kc3000-1',0,1,1,'link','next','one',3,0,'[]',2)",(stamp,))
        self.db.execute("INSERT INTO presence VALUES('secret','kc3000-1',0,?,0)", (stamp,))
        for run in (1,2):
            self.db.execute("INSERT INTO details VALUES(?,'secret',?,'{}')",(run,stamp))
        rows = audit()
        stats = evidence.summary(rows)
        self.assertEqual((stats["routes"],stats["heads"],stats["completed"]),(2,1,0))
        self.assertEqual((stats["rows"],stats["passed"],stats["reads24"]),(3,2,1))
        self.assertNotIn("secret",evidence.render(rows))
        self.assertEqual(rows[0]["next"],2)
        failure = a.dump(dict(version=5,accepted=False,missing=["p"],reason="secret"))
        self.db.execute("INSERT INTO filter_checks VALUES(1,?,'kc3000-1',0,2,0,?)",(stamp,failure))
        markdown = evidence.render(audit())
        self.assertIn("номер страницы не подтверждён",markdown)
        self.assertNotIn("secret",markdown)
        self.db.execute("UPDATE filter_checks SET at=? WHERE page=2",("2026-12-18T00:00:00+00:00",))
        self.assertIsNone(audit()[0]["gap"])
        self.db.execute("UPDATE presence SET misses=1")
        self.assertEqual(audit()[0]["seen24"],0)
        proof["evidence"]["f"]="local"
        proof["controls"]["f"]=False
        proof["excluded_rating"]=1
        self.db.execute("UPDATE filter_checks SET verified=0,report=?", (a.dump(proof),))
        local=audit()[0]
        self.assertEqual((local["passed"],local["local"]),(2,1))
        proof["excluded_rating"]=0
        self.db.execute("UPDATE filter_checks SET report=?", (a.dump(proof),))
        self.assertEqual(audit()[0]["pages"],0)

    def test_closed_cursor_resets_only_stuck_rotation(self):
        items = []
        for region in (0,1):
            self.db.execute("INSERT INTO crawl(target,rf,next,head) VALUES('x10',?,?,100)", (region,region*4))
            self.db.execute("INSERT INTO rotation VALUES('x10',?,5,0,'initial',4)",(region,))
            items.append(dict(target="x10",rf=region,chain=[],next=1))
        rotation.prepare(self.db,items,5)
        rows = list(self.db.execute("SELECT head,started,expected FROM crawl JOIN rotation USING(target,rf) ORDER BY rf"))
        self.assertEqual(tuple(rows[0]),(0,None,1))
        self.assertEqual(tuple(rows[1]),(100,"initial",4))

    def test_sparse_search_turn(self):
        stamp = self.now.isoformat()
        def add(lid,target,category,title):
            raw = a.dump(dict(title=title,price="40000"))
            self.db.execute("INSERT INTO inbox VALUES(?,?,?,?,1,0,0)",(lid,raw,stamp,target))
            self.db.execute("INSERT INTO qualified VALUES(?,'spb',?)",(lid,stamp))
            self.db.execute("INSERT INTO lanes VALUES(?,?,?)",(lid,category,target))
            self.db.execute("INSERT INTO presence VALUES(?,?,0,?,0)",(lid,target,stamp))
        add("g","3060-12","gpu","RTX 3060 12 GB")
        add("d","kc3000-1","ssd","Kingston KC3000 1TB")
        for i in range(3):
            self.db.execute("INSERT INTO presence VALUES(?,'3060-12',0,?,0)",(str(i),stamp))
            self.db.execute("INSERT INTO details VALUES(1,?,?,'{}')",(str(i),stamp))
        picks = queue.schedule(self.db,2,14,1,self.now.timestamp())
        self.assertEqual((picks[0]["slot"],picks[0]["id"]),("coverage","d"))
        self.assertEqual(queue.schedule(self.db,2,13,1,self.now.timestamp())[0]["id"],"g")
        self.db.execute("UPDATE presence SET misses=1 WHERE id='d'")
        self.assertEqual(queue.schedule(self.db,2,14,1,self.now.timestamp())[0]["id"],"g")
