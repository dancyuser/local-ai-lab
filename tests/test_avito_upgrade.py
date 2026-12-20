import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_upgrade import BASE, upgrade_report, upgrade_markdown


def basket(dual=False):
    parts = {k: k for k in sorted(BASE)}
    if dual:
        parts.update(gpu2="gpu", ram="larger")
    purchases = [dict(id=("second" if dual else "first") + k, roles=[k], price_rub=12500)
                 for k in parts]
    return dict(status="compatible", parts=parts, purchases=purchases,
                ram_gb=128 if dual else 64, total_rub=len(parts)*12500)


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.target = basket(True)
        self.data = dict(tier1=[basket()], tier2=[self.target])

    def test_increment_is_not_difference(self):
        small, large = upgrade_report(self.data)["thresholds"]
        self.assertEqual(small["above_budget_rub"], 12500)
        self.assertEqual(small["upgrade_rub"], 25000)
        self.assertEqual(small["cumulative_rub"], 125000)
        self.assertIsNone(large["direct_rub"])
        self.assertNotIn("second", upgrade_markdown(upgrade_report(self.data)))

    def test_kit_indivisible(self):
        self.target["purchases"] = [dict(id="kit", roles=list(self.target["parts"]), price_rub=112500)]
        self.assertEqual(upgrade_report(self.data)["thresholds"][0]["upgrade_rub"], 112500)

    def test_no_duplicate_purchase(self):
        for p in self.target["purchases"]:
            if p["roles"] == ["gpu2"]:
                p["id"] = "firstgpu"
        self.assertEqual(upgrade_report(self.data)["thresholds"][0]["upgrade_rub"], 25000)
        self.target["parts"]["gpu2"] = "different"
        self.assertIsNone(upgrade_report(self.data)["thresholds"][0]["upgrade_rub"])

    def test_unknown_and_migration(self):
        self.target["parts"]["board"] = "new"
        self.assertIsNone(upgrade_report(self.data)["thresholds"][0]["upgrade_rub"])
        self.target["status"] = "unknown"
        self.assertIsNone(upgrade_report(self.data)["thresholds"][0]["direct_rub"])

    def test_empty(self):
        self.assertIn("—", upgrade_markdown(upgrade_report(dict(tier1=[], tier2=[]))))

    def test_reuse_existing_dimm(self):
        self.data["tier1"][0]["parts"]["ram"] = "DDR4 RDIMM 1x64GB"
        self.target["parts"]["ram"] = "DDR4 RDIMM 2x64GB"
        self.target["purchases"].append(dict(id="firstram", roles=["ram"], price_rub=12500))
        self.target["total_rub"] += 12500
        self.target["status"] = "unknown"
        report = upgrade_report(self.data)
        self.assertIsNone(report["thresholds"][0]["upgrade_rub"])
        self.assertEqual(report["unverified"][0]["upgrade_rub"], 25000)
        self.assertIn("непроверенной", upgrade_markdown(report))
