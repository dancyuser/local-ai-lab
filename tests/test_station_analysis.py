import sqlite3
import sys
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import station_analysis as analysis
import avito_daily


class AnalysisTests(unittest.TestCase):
    def test_context_by_budget_keeps_real_device_boundaries_and_cheapest_tie(self):
        rows = [dict(id="b",gpu=["3060-12"]*2,ram_gib=128,rub=99000),
                dict(id="a",gpu=["3060-12"]*2,ram_gib=128,rub=95000),
                dict(id="c",gpu=["3090-24"],ram_gib=128,rub=125000),
                dict(id="d",gpu=["unknown"],ram_gib=128,rub=55000)]
        budgets = analysis.budget_memory(dict(candidates=rows))
        self.assertEqual(budgets["60000"],{})
        self.assertEqual(budgets["100000"]["32B_gpu"]["id"],"a")
        self.assertGreater(budgets["125000"]["32B_gpu"]["tokens"], budgets["100000"]["32B_gpu"]["tokens"])
        self.assertEqual(budgets["125000"]["32B_gpu"]["id"],"c")

    def test_names(self):
        rows = [(i,100,"a","city","item") for i in range(3)]
        rows += [(4,200,"b","city","item"),(5,100,None,"city","item")]
        x = analysis.statistics(rows)
        self.assertEqual((x["median"],x["by_name"],x["distinct"],x["named"]),(100,150,3,4))

    def test_model_change_prevents_mixing_revisions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"market.sqlite"
            sqlite3.connect(path).close()
            with patch.object(analysis,"classifier_digest",side_effect=["before","after"]), \
                    patch.object(analysis.station_pareto,"report",return_value={}):
                with self.assertRaisesRegex(RuntimeError,"Classifier changed"):
                    analysis.save(path)
            self.assertFalse((path.parent/"station-analysis.json").exists())

    def test_events(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table seen(id,at,data,price)")
        at = "2026-12-20T10:00:00Z"
        db.executemany("insert into seen values(?,?,?,?)", [
            (1,at,'{"mixed":true}',100),(2,at,'{}',200),(2,at,'{}',100),(3,at,'{}',100)])
        rows = [(i,"2026-12-20T13:00:00+03:00",100,"gpu","region","city","title") for i in (1,2,3)]
        with patch.object(analysis.history,"model_points",return_value=rows):
            result = analysis.market(db)
        self.assertEqual(result["segments"][0]["n"],1)
        self.assertEqual(result["conflicting_times"],1)

    def test_no_transplant_of_name_from_another_event(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table seen(id,at,data,price)")
        at = "2026-12-20T10:00:00Z"
        db.execute("insert into seen values (1,?,?,120)",("2026-12-19T09:00:00Z",'{"author":"old"}'))
        db.execute("insert into seen values (1,?,?,130)",(at,'{}'))
        with patch.object(analysis.history,"model_points",return_value=[(1,at,130,"gpu","region","city","title")]):
            result = analysis.market(db)
        self.assertEqual(result["segments"][0]["named"],0)
        self.assertEqual(result["price_changes_unknown_title"],1)

    def test_daily_export_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"market.sqlite"
            db = sqlite3.connect(path)
            try:
                db.execute("create table example(n)")
                db.execute("insert into example values(42)")
                db.commit()
                def write_derived(temp, requested):
                    self.assertIsNone(requested)
                    self.assertEqual(temp.execute("select n from example").fetchone()["n"],42)
                    temp.execute("update example set n=0")
                    temp.commit()
                with patch.object(avito_daily, "export",side_effect=write_derived):
                    avito_daily.daily_snapshot(path)
                self.assertEqual(db.execute("select n from example").fetchone()[0],42)
            finally:
                db.close()

    def test_daily_report_survives_trainer_error_and_skips_manual_day(self):
        with patch.object(avito_daily,"daily_snapshot"), patch("station_analysis.save") as save, \
                patch("avito_learning.scheduled",side_effect=ValueError("test")) as trainer:
            avito_daily.run_daily(datetime.now(timezone.utc).date())
            trainer.assert_not_called()
            save.assert_not_called()
            with self.assertRaises(ValueError):
                avito_daily.run_daily()
            save.assert_called_once_with(avito_daily.a.HOME/"market.sqlite")

    def test_saved_report_pipeline(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"market.sqlite"
            db = sqlite3.connect(path)
            try:
                db.execute("create table seen(id,at,data,price)")
                db.execute("insert into seen values (1,?,?,39000)",
                           ("2026-12-20T13:00:00Z",'{"author":"private_name","title":"RTX 3060 12GB","city":"city"}'))
                db.commit()
            finally:
                db.close()
            gap = dict(verified_pages=0,missing_pages=0,missing_rows=0,unknown_size_pages=0)
            kits = dict(run=0,kits=0,whole=0,with_reference=0,history=dict(kits=0,whole=0))
            builds = dict(tier1=[],tier2=[],eligible=0,missing_tier1=["ram"],missing_tier2=["gpu2"])
            with patch.object(analysis.avito_observations,"coverage_gaps",return_value=gap), \
                    patch.object(analysis.station_kits,"report",return_value=kits), \
                    patch("avito_builder.build_from_db",return_value=builds):
                analysis.save(path,now=datetime(2026,12,20,14,tzinfo=timezone.utc))
            data = (path.parent/"station-analysis.json").read_text(encoding="utf8")
            md = (path.parent/"station-analysis.md").read_text(encoding="utf8")
            self.assertNotIn("private_name",md+data)
            self.assertIn("Архив",md)
            self.assertIn("100 000",md)
            self.assertIn("qwen_batch",md)
            self.assertIn("Без корректного JSON",md)
            self.assertEqual(json.loads(data)["replay"]["added"],0)
            self.assertEqual(json.loads(data)["market"]["listings"],1)
