"""Offline checks for explicit model recovery and independent scoring."""
from pathlib import Path
from datetime import datetime
from contextlib import closing
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_model_versions as versions

l = versions.training
MODEL = dict(classes=["product", "parts", "broken"], vocabulary={}, idf=[],
             weights=[[], [], []], bias=[1, 0, 0])


class Versions(unittest.TestCase):
    def test_schedule_catches_up_once_after_a_gap(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(l.c.a,"HOME",Path(tmp)), \
                patch.object(l,"W",Path(tmp)/"learning"), patch.object(l,"run") as run:
            l.W.mkdir()
            l.save("audit.json",{})
            l.save("status.json",dict(date="2001-01-01"))
            run.side_effect=lambda:l.save("status.json",dict(date=l.day()))
            l.scheduled()
            l.scheduled()
            run.assert_called_once()

    def test_recovery_on_corruption_and_new_false_product(self):
        for corrupt in [True,False]:
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(l.c.a,"HOME",Path(tmp)),patch.object(l,"W",Path(tmp)/"learning"):
                l.W.mkdir()
                safer=dict(MODEL,bias=[0,0,3])
                bad=dict(MODEL,bias=[3,0,0])
                before=l.archive(safer)
                deployed=l.archive(bad)
                l.save("status.json",dict(date=l.day(),status="installed"))
                self.assertFalse(versions.status()["current"])
                previous=dict(active=deployed,fallback=before)
                row=dict(title="GPU",body="",text="gpu")
                checks=[("fresh",{"1":row},{"1":"broken"})]
                result=l.check_active(previous,None if corrupt else bad,checks)
                self.assertEqual(result["status"],"rolled_back")
                self.assertEqual(l.c.ot.load_model(Path(tmp)/"offer-model.json"),safer)
                self.assertIn(deployed,l.load("blocked.json"))
                with self.assertRaises(ValueError):
                    l.check_active(previous,safer,checks)

    def test_prospective_excludes_earlier_mentions_and_future_revisions(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE inbox(id,at,raw)")
            db.execute("CREATE TABLE details(id,at,data,run)")
            for t in ("seen","search_observations","offer_prices","qualified"):
                db.execute(f"CREATE TABLE {t}(id,at,since)")
            for n in range(5):
                db.execute("INSERT INTO inbox VALUES(?,?,?)",(str(n),"2026-01-02T01:00:00Z",
                    '{"title":"title%d","author":"name%d"}'%(n,n)))
                db.execute("INSERT INTO details VALUES(?,?,?,?)",(str(n),"2026-01-02T02:00:00Z",
                    '{"description":"desc%d"}'%n,1))
            db.execute("INSERT INTO seen(id,at) VALUES('0','2026-01-01T00:00:00Z')")
            db.execute("INSERT INTO details VALUES('1','2026-01-04T00:00:00Z','{}',2)")
            held=[dict(id="2",title="title3",body="")]
            batch=versions.prospective(db,held,datetime.fromisoformat("2026-01-02T00:00:00+00:00"),
                                        datetime.fromisoformat("2026-01-03T00:00:00+00:00"))
            self.assertEqual([r["id"] for r in batch],["4"])

    def test_score_counts_every_id_even_when_prefixes_match(self):
        rows={i:dict(title="RTX",body="",text="RTX") for i in ("a","b")}
        self.assertEqual(len(l.c.compare(rows,dict.fromkeys(rows,"product"),MODEL,MODEL)),2)
        stats=l.compare(rows,dict.fromkeys(rows,"product"),MODEL,MODEL)
        self.assertEqual(stats["total"],2)
        self.assertEqual(stats["classes"]["product"]["distinct"],1)

    def test_restore_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(l.c.a, "HOME", Path(tmp)), patch.object(l, "W", Path(tmp)/"learning"):
            l.W.mkdir()
            old = dict(MODEL, bias=[0, 0, 1])
            l.c.a.write("offer-model.json", l.c.a.dump(old))
            key = l.archive(MODEL)
            restored = versions.restore(key)
            self.assertEqual(l.load("versions/"+restored["before"]+".json"), old)
            self.assertEqual(l.c.ot.load_model(Path(tmp)/"offer-model.json"), MODEL)
            l.save("versions/"+key+".json", old)
            for invalid in [key,"../versions","0"*64]:
                with self.assertRaises(ValueError):
                    versions.restore(invalid)

    def test_independent(self):
        item = dict(id="1", title="RTX 3090", body="работает", full=True)
        result = versions.blind_score(MODEL, [item], {"1":"product"})
        self.assertEqual(result["raw_correct"], 1)
        with self.assertRaises(ValueError):
            versions.blind_score(MODEL,[item,item],{"1":"product"})
