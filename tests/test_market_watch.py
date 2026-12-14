import sys,unittest
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import market_watch as m
class WatchTest(unittest.TestCase):
    now=datetime(2026,12,14,12,tzinfo=timezone.utc)
    p=m.policy()
    def row(self,i=1,price=100000,at="2026-12-14T10:00:00Z",**kw):
        return {"url":f"https://www.avito.ru/test/fake_gpu_{9000000000+i}","observed_at":at,"target":"3090-24","sku_key":"rtx3090-24gb","region":"spb","condition":"used","identity":"exact","availability":"listed","price_rub":price,"price_basis":"unit","quantity":1,"delivery_rub":0,"extras_rub":0,"flags":[],**kw}
    def test_threshold_and_dedup(self):
        h=[self.row(i) for i in range(1,6)]
        b=self.row(6,80000,at="2026-12-14T11:00:00Z")
        result=m.triage(h,[b],self.p,self.now)
        self.assertEqual(result["alerts"][0]["asking_median_rub"],100000)
        self.assertAlmostEqual(result["alerts"][0]["discount_vs_asking_median"],.2)
        self.assertFalse(result["alerts"][0]["purchase_ready"])
        r=m.triage(h+[b],[{**b,"observed_at":"2026-12-14T12:00:00Z"}],self.p,self.now)
        self.assertEqual(r["events"],[]);self.assertEqual(r["coverage"]["unchanged"],1)
    def test_price_drop_and_unknown(self):
        old=self.row()
        b=self.row(price=89000,at="2026-12-14T11:00:00Z",delivery_rub=None)
        r=m.triage([old],[b],self.p,self.now)
        self.assertEqual(r["alerts"][0]["reasons"],["own_asking_price_drop"])
        self.assertIsNone(r["alerts"][0]["known_delivered_total_rub"])
        self.assertEqual(r["alerts"][0]["priority"],"review")
    def test_no_false_comparables(self):
        h=[self.row(i,condition="new") for i in range(1,6)]
        self.assertEqual(m.triage(h,[self.row(6,1000)],self.p,self.now)["alerts"],[])
        h=[self.row(i,at="2026-12-01T10:00:00Z") for i in range(1,6)]
        self.assertEqual(m.triage(h,[self.row(6,1000)],self.p,self.now)["alerts"],[])
        h=[self.row(i) for i in range(1,6)]
        self.assertEqual(m.triage(h,[self.row(6,1000,flags=["known_fault"])],self.p,self.now)["alerts"],[])
    def test_schema_and_lot(self):
        for row in [self.row(seller_name="private"),self.row(url=self.row()["url"]+"?sellerId=x"),self.row(price_rub=True),self.row(price_basis="unknown"),self.row(observed_at="2026-12-14T10:00:00"),self.row(condition="defective")]:
            with self.assertRaises(ValueError):m.validate(row,self.p,self.now)
        self.assertEqual(m.asking_total(self.row(quantity=2,price_basis="lot")),100000)
        self.assertEqual(m.asking_total(self.row(quantity=2)),200000)
        with self.assertRaises(ValueError):m.validate_history([self.row(),self.row(at="2026-12-14T11:00:00Z")],self.p,self.now)
    def test_stress(self):
        self.assertEqual(m.loss_stress(70000,0,10000,70000),{"unrecovered_loss_rub":60000,"total_to_replace_rub":130000,"probability":None})
        self.assertIsNone(m.loss_stress(70000,None,0,70000)["unrecovered_loss_rub"])
