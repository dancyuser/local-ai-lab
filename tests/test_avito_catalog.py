from pathlib import Path
import json
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_catalog as c
from avito_price_audit import compare

NOW="2026-12-19T21:21:57+00:00"


def sample(**kwargs):
    row=dict(id="sample",url="https://avito.ru/test",title="RTX 3090 24 GB",rating="4,9",delivery=True,
             detail_at=NOW,last_seen=NOW,region="rf",status="в выдаче",matched=True,category="gpu",
             target="3090-24",query="3090-24",pending=False,last_price=145000,
             offer_type=dict(kind="product",source="detail"),offer_facts=dict(composition="product",condition="working"))
    return dict(row,**kwargs)


class Catalog(unittest.TestCase):
    def entry(self,**kw):
        row=sample(**kw)
        return c.build([row],compare([row],NOW))["rows"][0]

    def test_levels(self):
        self.assertEqual(self.entry()["tier"],"strict")
        self.assertEqual(self.entry(offer_facts=dict(condition="unknown",composition="product"))["tier"],"promising")
        self.assertEqual(self.entry(rating="4,6")["tier"],"review")
        self.assertEqual(self.entry(offer_facts=dict(condition="broken"))["tier"],"excluded")
        self.assertEqual(self.entry(status="пропуск",pending=True)["tier"],"archive")
        self.assertEqual(self.entry(detail_at="2026-12-16T00:00:00Z")["tier"],"reread")

    def test_composition_separate_from_freshness(self):
        for key,tier in (("catalog_lot","lot"),("catalog_multi","multi")):
            item=self.entry(**{key:dict(reason="состав")})
            self.assertEqual(item["tier"],tier)
            self.assertNotEqual(item["decision"],"candidate")
            stale=self.entry(**{key:dict(reason="состав")},detail_at="2026-12-15T00:00:00Z")
            self.assertEqual((stale["tier"],stale["form"]),("reread",tier))

    def test_no_duplicates_or_script_injection(self):
        row=sample(title="</script><script>bad()</script>",url="javascript:bad()")
        files={}
        c.publish([row],compare([row],NOW),files.__setitem__)
        self.assertNotIn(row["title"],files["catalog.html"])
        self.assertNotIn(row["url"],files["catalog.html"])
        self.assertEqual(json.loads(files["catalog.json"])["rows"][0]["title"],row["title"])
        with self.assertRaises(ValueError):
            c.build([row,row],compare([row,row],NOW))
        with self.assertRaises(ValueError):
            c.build([],compare([row],NOW))

    def test_defect_overrides_claim(self):
        from avito_facets import inspect_offer
        facts=inspect_offer("Материнская плата","В рабочем состоянии. Имеются дефекты. Под запчасти.")
        self.assertEqual(self.entry(offer_facts=facts)["tier"],"excluded")
