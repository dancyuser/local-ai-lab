import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_price_audit import audit, MODELS


def offer(i=1, **overrides):
    row = dict(query="3090-24", region="rf", id=str(i), title="RTX 3090 24 ГБ", status="в выдаче",
               pending=False, detail_at="2026-12-19", url=f"https://example.org/{i}", last_price=70000,
               offer_type=dict(kind="product", source="detail"),
               offer_facts=dict(condition="working", composition="product"))
    return {**row, **overrides}


class AuditTest(unittest.TestCase):
    def group(self, *rows):
        return audit(rows, "3090-24", MODELS["3090-24"])["regions"]["rf"]

    def test_models(self):
        for title in ["RTX 3090 Ti 24GB", "RTX3090 20GB", "RTX 3060 24GB", "Коробка RTX3090 24GB"]:
            self.assertFalse(self.group(offer(title=title))["counts"]["candidate"])

    def test_filters(self):
        for overrides in [dict(status="пропуск"), dict(pending=True), dict(price_hints=[3000]),
                          dict(kit_hint=True), dict(offer_facts={}), dict(offer_type={}),
                          dict(last_price=150001), dict(url=""), dict(risk_hint=True)]:
            self.assertFalse(self.group(offer(**overrides))["counts"]["candidate"])

    def test_median_and_sources(self):
        rows = [offer(i, last_price=p) for i, p in enumerate([65000, 70000, 90000])]
        self.assertIsNone(self.group(*rows[:2])["candidate_median"])
        group = self.group(*rows, offer(4, last_price=3000, category="accessory"),
                           offer(5, region="spb", last_price=50000))
        self.assertEqual(group["candidate_median"], 70000)
        self.assertEqual(group["sources"][-1]["url"], "https://example.org/4")
from avito_price_audit import compare, render

class ReportTest(unittest.TestCase):
    def test_grouping_and_staleness(self):
        now="2026-12-19T06:00:00+00:00"
        def row(i,**kw):
            base=dict(matched=True,query="other",target="3090-24",detail_at=now,url=f"https://avito.ru/{i}")
            return offer(i,**{**base,**kw})
        report=compare([row(1),row(2),row(3),row(4,detail_at="2026-12-17T00:00:00+00:00"),
                        row(5,detail_at="2026-12-19T01:00:00+00:00",price_changed_at=now),
                        row(6,matched=False),row(7,url="javascript:alert(1)",title="RTX 3090 24GB <b>"),
                        row(8,title="RTX 3090 24GB /3060")],now)
        group=report["groups"][0]
        self.assertEqual(group["target"],"3090-24")
        self.assertEqual(group["candidate_median"],70000)
        self.assertEqual(group["counts"],dict(candidate=3,stale_detail=2,unmatched=1,
                                              missing_source_or_price=1,ambiguous_title=1))
        html=render(report)
        self.assertNotIn("javascript:",html)
        self.assertIn("&lt;b&gt;",html)

    def test_automatic_reports(self):
        import sqlite3
        from unittest.mock import patch
        from contextlib import closing
        import avito_prices
        with closing(sqlite3.connect(":memory:")) as db, patch.object(avito_prices.a,"write") as write:
            _, save=avito_prices.build(db)
            save([offer(target="other",matched=True)])
            self.assertEqual({call.args[0] for call in write.call_args_list},
                             {"search-prices.html","search-prices.json","comparable-prices.html","comparable-prices.json"})
            self.assertIn("unsupported",write.call_args_list[0].args[1])
