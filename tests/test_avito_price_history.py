from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_price_history import public_history, validate_history


class PriceHistoryTest(unittest.TestCase):
    def test_later_ambiguous_or_unknown_model_invalidates_daily_band(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE seen(id,at,price,data)")
            def put(lid, hour, price, title="RTX 3090 24 GB"):
                db.execute("INSERT INTO seen VALUES(?,?,?,?)", (
                    lid,f"2026-12-18T0{hour}:00:00Z",price,json.dumps(dict(title=title,city="moskva"))))
            for lid in range(1,7):
                put(lid,0,100)
            put(1,1,60,"Коробка")
            put(2,1,75)
            put(2,1,90)
            put(3,1,150001)
            row = public_history(db)["days"][0]
            self.assertEqual(row["groups"][0]["count"],3)
            self.assertEqual((row["priced_times"],row["conflicting_times"]),(7,1))

    def test_days_and_privacy(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE seen(id,at,price,target,data);
                CREATE TABLE offer_prices(id,at,price);
                INSERT INTO offer_prices VALUES
                 ('secret0','2026-12-19T20:00:00Z',100),
                 ('secret0','2026-12-19T21:00:00Z',150000),
                 ('secret1','2026-12-19T21:00:00Z',150001),
                 ('secret2','2026-12-19T20:00:00Z',55);
            """)
            for i, price in enumerate([100, 200, 300, 400]):
                db.execute("INSERT INTO seen VALUES(?,?,?,?,?)", (
                    f"secret{i}", "2026-12-19T23:00:00+03:00", price, "3090-24",
                    json.dumps(dict(title="RTX 3090 24 GB secret", city="secret"))))
            payload = public_history(db)
            self.assertTrue(db.in_transaction)
            self.assertEqual(public_history(db), payload)
        self.assertNotIn("secret", json.dumps(payload))
        a, b = payload["days"]
        self.assertEqual((a["observed_times"], a["conflicting_times"]), (4, 1))
        self.assertEqual(a["groups"][0]["median"], 200)
        self.assertEqual((b["day"], b["priced_times"], b["price_increases"]), ("2026-12-20", 1, 1))
        self.assertEqual(b["groups"], [])
        a["groups"][0]["model"] = "secret"
        with self.assertRaises(ValueError):
            validate_history(payload)
        with self.assertRaises(ValueError):
            validate_history(dict(payload, url="secret"))

    def test_small_groups_and_last_price(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE seen(id,at,price,target,data)")
            for i in (0, 1, 2, 3, 4):
                db.execute("INSERT INTO seen VALUES(?,?,?,?,?)", (
                    i % 4 + 1, f"2026-12-19T0{i}:00:00Z", 100 + i, "3090-24",
                    json.dumps(dict(title="RTX 3090 24 GB", city="sankt-peterburg"))))
                if i == 1:
                    self.assertFalse(public_history(db)["days"][0]["groups"])
            g = public_history(db)["days"][0]["groups"][0]
            self.assertEqual((g["count"], g["median"], g["q1"], g["q3"]), (4, 102.5, 101.75, 103.25))
