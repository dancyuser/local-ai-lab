import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_orientation as market
from avito_facets import inspect_offer
from avito_recognition_replay import price_audit, render_kit_prices
from avito_price_audit import reason, PATTERNS

END="2026-12-20T00:00:00+00:00"


def offer(i,**kw):
    row=dict(id=str(i),title="RTX 3090 24 GB",target="3090-24",matched=True,category="gpu",
             url=f"https://avito.ru/{i}",region="rf",delivery=True,rating=4.7,
             last_price=120000,pending=False,status="пропуск",detail_at=END,last_seen=END,
             offer_type=dict(kind="product",source="detail"),
             offer_facts=dict(condition="unknown",composition="product"))
    return {**row,**kw}


def report(rows):
    catalog=dict(at=END,rows=[dict(id=x["id"],tier="archive",condition="unknown") for x in rows])
    details={x["id"]:market.evidence("без предоплаты","Состояние: Б/у","secret"+str(i//3))
             for i,x in enumerate(rows)}
    return market.build(rows,catalog,details)


class OrientationTest(unittest.TestCase):
    def test_archive_not_recommendation(self):
        rows=[offer(i,last_price=p) for i,p in enumerate([110000,120000,130000,140000,150000])]
        self.assertEqual(reason(rows[0],PATTERNS["3090-24"]),"inactive")
        data=report(rows)
        self.assertEqual(data["sources"],5)
        self.assertNotIn("secret",json.dumps(data))
        self.assertNotIn("avito.ru",json.dumps(market.aggregate(data)))
        g=market.aggregate(data)["models"]["3090-24"]
        self.assertEqual((g["median"],g["by_name"],g["q1"],g["q3"]),(130000,132500,120000,140000))
        self.assertEqual((g["cap_hits"],g["working"],g["current_n"]),(1,0,0))
        self.assertFalse(market.aggregate(report(rows[:4]))["models"])

    def test_rejections(self):
        for opts in (dict(price_changed_at="2026-12-21T00:00:00+00:00"),
                     dict(detail_at="2026-11-19T00:00:00+00:00"),
                     dict(last_seen="2026-12-21T00:00:00+00:00"),
                     dict(pending=True),dict(offer_facts={"condition":"unchecked"}),
                     dict(rating=4.6),dict(delivery=False),dict(price_hints=[10000]),
                     dict(title="RX 5700 XT как RTX 3090 24 GB"),dict(url="javascript:alert()")):
            self.assertEqual(report([offer(1,**opts)])["sources"],0,opts)
        with self.assertRaises(ValueError):
            report([offer(1),offer(1)])
        with self.assertRaises(ValueError):
            market.build([],dict(at=END,rows=[dict(id="1")]),{})

    def test_kit_kept_separate(self):
        lot=dict(lot_price=120000,parts=[],warnings=[])
        data=report([offer(1,title="<script>",catalog_lot=lot)])
        self.assertEqual((len(data["kits"]),data["sources"]),(1,0))
        self.assertIn("&lt;script&gt;",market.render(data))
        lot["warnings"].append("Цена за одну позицию")
        self.assertFalse(report([offer(1,catalog_lot=lot)])["kits"])

    def test_terms(self):
        for text in ("под заказ","не проверял","только обмен","требуется предоплата"):
            self.assertTrue(market.evidence(text,"","")["restricted"])
        self.assertTrue(market.evidence("Цена за весь комплект","","")["whole"])
        self.assertFalse(market.evidence("Предоплата или оплата по факту","","")["restricted"])
        for text in ("Работает только при -200 МГц","Иногда выкидывает фокусы","Дребезжит кулер"):
            self.assertEqual(inspect_offer("RTX 3060",text)["condition"],"unchecked",text)

    def test_frozen_cohort(self):
        prior={"1":dict(tier="lot",lot=dict(price_basis="unknown")),
               "2":dict(tier="lot",lot=dict(price_basis="likely"))}
        current={"1":dict(tier="review",title="<abc>",price=1000,reason="проверка")}
        rows=price_audit(prior,current)
        self.assertEqual([r["issue"] for r in rows],["reclassified"])
        self.assertIsNone(rows[0]["total"])
        self.assertIn("&lt;abc&gt;",render_kit_prices(dict(price_audit=rows,at=END)))
