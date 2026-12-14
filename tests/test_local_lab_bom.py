import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import local_lab
import bom_plan

class PilotTest(unittest.TestCase):
    def test_smoke_success_and_no_native_claim(self):
        answers=iter(["НЕТ","90","E02","НЕИЗВЕСТНО"])
        with patch.object(local_lab,"request",side_effect=lambda *a: {"answer":next(answers),"finish":"stop"}):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["successes"],4)
        self.assertFalse(r["ranking_eligible"])
        self.assertFalse(r["physical_power_measured"])
        self.assertTrue(all("answer" not in x for x in r["rows"]))
    def test_failed_requests_count(self):
        with patch.object(local_lab,"request",side_effect=OSError):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["attempts"],4)
        self.assertEqual(r["successes"],0)
    def test_truncation_not_success(self):
        with patch.object(local_lab,"request",return_value={"answer":"НЕТ","finish":"length"}):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["successes"],0)
    def test_hash_validation(self):
        with self.assertRaises(ValueError):
            local_lab.run(8080,"test","x","fake","b"*64,1)
    def test_bom(self):
        rows=bom_plan.main()
        self.assertEqual(len(rows),8)
        self.assertTrue(all(not x["purchase_ready"] for x in rows))
        self.assertTrue(all(x["planning_low_rub"]<=x["planning_high_rub"] for x in rows))
        self.assertEqual(next(x for x in rows if x["id"]=="X99-3060-64")["scenario_subtotal_rub"],108493)
        self.assertEqual(next(x for x in rows if x["id"]=="MR9D-3060-64-NV3")["planning_low_rub"],87288)
