import sys
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_configurations import build, band, quote

NOW = datetime(2026,12,19,tzinfo=timezone.utc)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.sources = []
        self.snapshot = dict(groups=[dict(region="rf", sources=self.sources)])
        self.review = dict(offers={}, extras={"MR9D/1":[9000,15000],"MR9D/2":[10000,15000]})
        self.add("kit", 30000, {"H112":1, "H108":1, "ram:MR9D":4})
        self.add("gpu", 50000, {"H10":1})
        self.add("ssd", 10000, {"KC3000":1})

    def add(self, lid, cost, parts):
        binding = dict(title="Test", url="https://www.avito.ru/test_"+lid,
                       last_price=cost, detail_at=NOW.isoformat())
        self.sources.append(dict(binding, id=lid, delivery=True, rating="4,7",
                                 decision="candidate", last_seen=NOW.isoformat()))
        self.review["offers"][lid] = dict(binding, available=True, exact_model=True, working=True,
             budget_eligible=True, quantity=1, basis="lot", parts=parts, shipping=0)

    def rows(self):
        return build(self.snapshot,self.review,NOW)["configurations"]

    def test_exact_cover(self):
        self.add("board", 1000, {"H112":1})
        row, = self.rows()
        self.assertEqual((row["low"],row["high"]), (99000,105000))
        self.assertEqual(row["budgets"], {"100000":"crosses","150000":"within"})
        self.assertEqual(len(row["items"]),3)
        self.assertFalse(row["compatibility"]["purchase_ready"])
        self.assertEqual(row["stage"],"initial")
        self.assertEqual(band(150000,150000,150000),"within")

    def test_dual(self):
        self.add("second",35000,{"H10":1})
        self.assertEqual([x["stage"] for x in self.rows()],["initial","dual"])
        self.assertEqual(self.rows()[-1]["high"],140000)

    def test_budget_and_unknown(self):
        self.review["offers"]["ssd"].pop("shipping")
        self.assertIsNone(self.rows()[0]["high"])
        self.add("gpu",140000,{"H10":1})
        self.sources.pop(1)
        self.assertEqual(self.rows(),[])

    def test_conflict_and_stale(self):
        self.sources.append(dict(self.sources[1], last_price=42000))
        self.assertFalse(self.rows())
        self.sources.pop()
        self.sources[1]["last_seen"]=(NOW-timedelta(days=2)).isoformat()
        self.assertFalse(self.rows())

    def test_review(self):
        for change in [dict(delivery=False),dict(rating="4,6"),dict(title="Other"),
                       dict(price_changed_at=(NOW+timedelta(seconds=1)).isoformat())]:
            old = self.sources[1]
            self.sources[1] = dict(old,**change)
            self.assertFalse(self.rows())
            self.sources[1]=old

    def test_lot(self):
        self.add("ram",4000,{"ram:MR9D":2})
        r = self.review["offers"]["ram"]
        s = dict(self.sources[-1],region="rf")
        r.update(shipping=500)
        self.assertEqual(quote(s,r,NOW,set(r["parts"]))["delivered"],4500)
        r.update(quantity=2,basis="unit")
        self.assertEqual(quote(s,r,NOW,set(r["parts"]))["delivered"],8500)
