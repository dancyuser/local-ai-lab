import sys,unittest
from pathlib import Path
from datetime import date
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
import upgrade_graph as ug
import hardware_compatibility as hc
import market_lifecycle as ml
class UpgradeTests(unittest.TestCase):
    def test_pcie(self):
        self.assertAlmostEqual(hc.pcie_payload_gbs(3,16),15.753846,places=5)
        self.assertAlmostEqual(hc.pcie_payload_gbs(4,8),hc.pcie_payload_gbs(3,16))
        self.assertIsNone(hc.pcie_payload_gbs(4,None))
        with self.assertRaises(ValueError):hc.pcie_payload_gbs(4,24)
    def test_bridge_scope(self):
        d=hc.read("compatibility/boards-2026-12-14.json")
        a=hc.bridge_check(d,["A100 PCIe"]*2,40.64,3)
        self.assertEqual(a["nominal_one_direction_gbs"],300);self.assertEqual(a["nominal_bidirectional_sum_gbs"],600)
        self.assertIsNone(a["measured_gbs"]);self.assertFalse(a["physical_fit_verified"])
        self.assertIsNone(hc.bridge_check(d,["RTX 3090"]*2,40.64,1)["nominal_one_direction_gbs"])
        self.assertIn("connector_pitch_mismatch",hc.bridge_check(d,["A100 PCIe"]*2,60.96,3)["hard_blocks"])
        self.assertTrue(hc.bridge_check(d,["Tesla V100 PCIe 16GB"]*2,40.64,1)["hard_blocks"])
    def test_lifecycle(self):
        r=ml.audit([{"id":"a","observed":"2026-12-13","source_snapshot_age_days_approx":10,"url":"https://example.com","price_rub":100},{"id":"b","observed":"2026-12-14","url":"https://example.com","price_rub":None}],date(2026,12,14))
        self.assertEqual(r["offers"][0]["freshness"],"stale")
        self.assertEqual(r["summary"]["verified_checkout"],0)
        self.assertFalse(r["shared_url_candidates"][0]["same_listing_verified"])
    def test_graph(self):
        g=ug.build("MR9D-3060-PALIT-NV3")
        self.assertGreater(g["summary"]["reachable_nodes"],20)
        self.assertTrue(g["base_planning_eligible"])
        p=g["goals"]["tier2_same_platform"]
        self.assertTrue(p["target"]["tier2_capacity_target"])
        self.assertEqual(p["target"]["platform"],"MR9D")
        self.assertIsNone(p["full_lifecycle_cost_rub"])
        self.assertEqual(p["incremental_known_parts_range_rub"][1],sum(s["known_parts_cost_range_rub"][1] for s in p["steps"]))
        self.assertTrue(all(not s["purchase_ready"] for s in p["steps"]))
        self.assertTrue(all(not n["compatibility"]["fit_verified"] for n in g["nodes"]))
        self.assertTrue(any(e["action"]=="migrate_sp3" and "ram" in e["replaced_component_groups"] for e in g["edges"]))
    def test_direct_vs_staged_and_cuda_gate(self):
        g=ug.build("MR9D-3060-PALIT-NV3")
        direct=g["goals"]["tier3_allow_migration"];staged=g["goals"]["tier3_via_selected_tier2"]
        self.assertIsNotNone(direct);self.assertIsNotNone(staged)
        self.assertLessEqual(direct["incremental_known_parts_range_rub"][1],staged["incremental_known_parts_range_rub"][1])
        self.assertEqual(direct["target"]["gpu_offers"],["3090","3090"])
        self.assertTrue(any("cuda_primary_policy" in e["hard_blocks"] for e in g["edges"]))
        self.assertEqual(g["goals"]["tier3_sp3_destination"]["target"]["platform"],"SP3")
        self.assertTrue(any(e["action"]=="replace_gpu_in_pair" for e in staged["steps"]))
    def test_sp3_not_budget_approved(self):
        g=ug.build("SP3-3060-PALIT-NV3")
        self.assertFalse(g["base_planning_eligible"])
        self.assertEqual(g["start"]["compatibility"]["reference_dimm_slots"],16)
        self.assertFalse(any(e["action"]=="migrate_sp3" for e in g["edges"]))
    def test_reference_gate(self):
        d=hc.read("compatibility/boards-2026-12-14.json");data=ug.read(ug.INPUT)
        hw={x["id"]:x for x in ug.read("hardware/registry.json")}
        p=next(x for x in data["platforms"] if x["id"]=="X99-PARTS")
        g=data["gpus"][0]
        c=hc.evaluate(p,[g]*3,512,16,8,d,hw,data["power_assumption"])
        self.assertIn("reference_full_gpu_slots_exceeded",c["hard_blocks"])
        self.assertIn("dimm_slots_exceeded",c["hard_blocks"])
        self.assertIn("reference_ram_capacity_exceeded",c["hard_blocks"])
