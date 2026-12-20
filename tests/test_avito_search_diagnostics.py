import json
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_search_diagnostics as audit
from avito_stream import query


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.at="2026-12-19T12:00:00+00:00"
        self.g=dict(id="gpu",query="RTX 3060",category="gpu",title_pattern=r"\b3060\b")
        self.cfg=dict(groups=[self.g,dict(self.g,id="disabled",title_pattern="GPU",enabled=False)],audit_revision=5)
        self.record=dict(id="1234567",region="spb",query="gpu",matched=True,
                         url="https://www.avito.ru/sankt-peterburg/tovary_dlya_kompyutera/test_1234567",
                         title="GPU",price="40000",last_price=40000,last_seen=self.at,
                         detail_at=self.at,status="в выдаче",pending=False)
        self.row=dict(self.record,tier="promising",price=40000)
        self.catalog=dict(at=self.at,rows=[self.row])

    def test_independent_scenarios_and_bounded_cohort(self):
        result=audit.analyze([self.record],self.catalog,self.cfg)
        self.assertEqual(result["scenarios"]["saved_miss"]["total"],0)
        self.assertEqual(result["scenarios"]["title_miss"]["tiers"],{"promising":1})
        self.assertEqual(result["categories"],{"gpu":1})
        self.assertEqual(result["by_region"]["spb"]["useful"],1)
        self.assertEqual(result["by_query"]["gpu"]["total"],1)
        for records,rows in (([self.record]*2,[self.row]),([self.record],[]),
                             ([self.record],[dict(self.row,price=20)]),
                             ([self.record],[self.row]*2)):
            with self.assertRaises(ValueError):
                audit.analyze(records,dict(self.catalog,rows=rows),self.cfg)

    def test_price_sources(self):
        prices=dict(at=self.at,total=1,groups=[dict(sources=[self.row])],kits=[])
        d=audit.analyze([self.record],self.catalog,self.cfg,prices)
        self.assertEqual(d["price_impact"]["title_miss"],dict(parts=1,kits=0))
        self.assertEqual(d["price_impact"]["narrow"],dict(parts=0,kits=0))
        for invalid in (dict(prices,kits=[self.row]),dict(prices,at="later"),
                        dict(prices,groups=[],kits=[dict(self.row,price=1)])):
            with self.assertRaises(ValueError):
                audit.analyze([self.record],self.catalog,self.cfg,invalid)

    def test_visibility_and_rechecks(self):
        for tier,status,visible in (("archive","устарело",0),("reread","в выдаче",1)):
            before=dict(self.record,status=status)
            after=dict(self.row,tier=tier,status=status,reason="Срок")
            report=audit.analyze([before],dict(self.catalog,rows=[after]),self.cfg)
            self.assertEqual(report["visible"],visible)
            self.assertEqual(report["evaluated"],0)
            self.assertEqual(report["useful"],0)

    def test_defer_is_scoped(self):
        self.assertEqual(audit.defer_reason("i7-x99","Intel Core i7 3820"),"i7")
        self.assertEqual(audit.defer_reason("sp3-kit","Петли Acer"),"sp3")
        self.assertEqual(audit.defer_reason("gpu","Вентилятор для RTX"),"accessory")
        for q,title in (("cpu","Intel Core i7 3820"),("i7-x99","i7 5820K"),
                        ("i7-x99","i7 3820 / 5820K"),("sp3-kit","Вентилятор + процессор"),
                        ("sp3-kit","Комплект SP3"),("sp3-kit","EPYC 7742")):
            self.assertIsNone(audit.defer_reason(q,title))

    def test_as_of_and_html(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE filter_checks(at,target,rf,page,report); CREATE TABLE details(id,at);")
        path=query(self.g,0)["url"].split(".ru")[1].split("-ASg")[0]
        good=dict(version=5,evidence=dict(q="url",s="url",pmax="url",f="control"),controls=dict(f=True),
                  path=path,actual=1,accepted=True,rows=1,counts=dict(passed=1))
        tomorrow="2026-12-20T01:00:00+00:00"
        for stamp,payload in ((self.at,good),(tomorrow,dict(good,accepted=False))):
            db.execute("INSERT INTO filter_checks VALUES(?,'gpu',0,1,?)",(stamp,json.dumps(payload)))
        for stamp in (self.at,self.at,tomorrow,"2026-12-18T12:00:00+00:00"):
            db.execute("INSERT INTO details VALUES(1,?)",(stamp,))
        obs=audit.observations(db,self.cfg,self.at)
        self.assertEqual(obs["first_pages"],dict(confirmed=1,waiting=1))
        self.assertEqual((obs["reads_24h"],obs["distinct_24h"]),(2,1))
        obs["routes"][0]["path"]="<script>"
        report=audit.analyze([self.record],self.catalog,self.cfg)
        html=audit.render(dict(report,observations=obs))
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>",html)
