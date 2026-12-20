from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_market_history import audit, summarize, model_points, windows


class MarketHistoryTest(unittest.TestCase):
    def test_cross_source_conflicts_and_event_time_flags(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE search_observations(id,at,price,city,title);
                CREATE TABLE seen(id,at,price,data);
                CREATE TABLE offer_prices(id,at,price);
            """)
            title = "RTX 3090 24 GB"
            stamp = "2026-12-18T12:00:00Z"
            equivalent = "2026-12-18T15:00:00+03:00"
            for lid,extra in enumerate([dict(mixed=True),dict(seller_issue="risk"),
                                         dict(title="RTX 3060 12 GB"),dict(city="sankt-peterburg"),{},{}],1):
                db.execute("INSERT INTO search_observations VALUES(?,?,?,?,?)",(lid,stamp,100,"moskva",title))
                item = dict(title=title,city="moskva")
                item.update(extra)
                db.execute("INSERT INTO seen VALUES(?,?,?,?)",(lid,equivalent,100,json.dumps(item)))
            db.execute("INSERT INTO offer_prices VALUES(?,?,?)",(5,stamp,99))
            db.execute("INSERT INTO seen VALUES(?,?,?,?)",(6,"2026-12-17T12:00:00Z",100,'{"mixed":true}'))
            self.assertEqual([x[0] for x in model_points(db)],[6])

    def test_changed_title_and_unrecognized_latest_quote(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE seen(id,at,price,data)")
            for hour, title, price in [(0,"RTX 3090 24 GB",100),(1,"rtx   3090 24 gb",90),
                                       (2,"RTX 3060 12 GB",80),(3,"Коробка",60),(4,None,50)]:
                db.execute("INSERT INTO seen VALUES(?,?,?,?)",
                           ("x",f"2026-12-18T0{hour}:00:00Z",price,json.dumps(dict(title=title,city="moskva"))))
            day = windows(db,datetime(2026,12,18,12,tzinfo=timezone.utc))["periods"][0]
            self.assertEqual(day["groups"],[])
            self.assertEqual(day["price_decreases"],4)
            self.assertEqual(day["price_changes_same_title"],1)
            self.assertEqual(day["price_changes_changed_title"],2)
            self.assertEqual(day["price_changes_unknown_title"],1)

    def test_repeat_return_and_duplicate(self):
        result = summarize([("a", f"2026-12-17T0{i}:00:00Z", price)
                            for i, price in enumerate([100, 100, 80, 100, None])]
                           + [("a", "2026-12-17T05:00:00+03:00", 80)])
        self.assertEqual((result["price_increases"], result["price_decreases"]), (1, 1))
        self.assertEqual(result["median_repeat_span_hours"], 4)
        self.assertEqual(result["rows"][0]["priced_times"], 4)

    def test_conflict_and_singleton(self):
        points = [("a", "2026-12-17T00:00:00Z", p) for p in (100, 200)]
        points.append(("b", "2026-12-17T00:00:00Z", 150001))
        result = summarize(points)
        self.assertEqual(result["conflicting_times"], 1)
        self.assertIsNone(result["median_repeat_span_hours"])
        self.assertEqual(summarize(points, "b")["rows"][0]["history"], [])

    def test_read_only(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            path = Path(tmp) / "test #1.sqlite"
            with self.assertRaises(sqlite3.OperationalError):
                audit(path)
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE offer_prices(id, at, price);
                    CREATE TABLE seen(id, at, price);
                    CREATE TABLE details(id, at);
                    CREATE TABLE inbox(id, at);
                    CREATE TABLE presence(id, last_seen);
                    INSERT INTO seen VALUES ('a','2026-12-17T00:00:00Z',120);
                    INSERT INTO offer_prices VALUES ('a','2026-12-17T01:00:00Z',100);
                    INSERT INTO presence VALUES ('a','2026-12-17T02:00:00Z');
                """)
            before = path.read_bytes()
            result = audit(path)
            self.assertEqual(result["price_decreases"], 1)
            self.assertEqual(result["median_repeat_span_hours"], 2)
            self.assertEqual(path.read_bytes(), before)


    def test_windows(self):
        from datetime import datetime, timezone
        from avito_market_history import windows, report
        import json
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE seen(id,at,price,target,data)")
            def put(lid,day,price,city="moskva",title="RTX 3090 24 GB"):
                db.execute("INSERT INTO seen VALUES(?,?,?,?,?)",(
                    lid,f"2026-12-{day:02d}T00:00:00Z",price,"3090-24",json.dumps(dict(title=title,city=city))))
            put("a",1,80)
            put("b",9,90)
            put("b",16,110)
            put("c",16,110)
            put("d",16,120)
            put("e",16,130)
            put("f",16,135,"sankt-peterburg")
            put("g",16,135,title="RTX 3090 Ti 24 GB")
            put("h",16,135,title="RTX 3090 24 GB + RTX 3060")
            put("i",16,100)
            put("i",16,110)
            put("j",22,100)
            week,fortnight,month=windows(db,datetime(2026,12,20,tzinfo=timezone.utc))["periods"]
            self.assertEqual((week["listings"],week["first_observed"]),(8,7))
            self.assertEqual((fortnight["price_increases"],week["price_increases"]),(1,0))
            self.assertEqual(month["listings"],9)
            self.assertEqual(week["possible_duplicates"],[["b","c"]])
            group,local=week["groups"]
            self.assertEqual((group["q1"],group["median"],group["q3"]),(110,115,122.5))
            self.assertEqual(local["count"],1)
            self.assertIsNone(local["median"])
            writes={}
            report(db,writes.__setitem__)
            self.assertEqual(set(writes),{"market-history.json","market-history.html"})

    def test_missing_optional_tables(self):
        from avito_market_history import report
        with closing(sqlite3.connect(":memory:")) as db:
            data=report(db,lambda *_:None)
            self.assertTrue(all(p["listings"]==0 for p in data["periods"]))
