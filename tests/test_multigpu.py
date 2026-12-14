import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
from upgrade_graph import build
from lifecycle_optimizer import optimize,CATEGORIES
from nvbandwidth_import import import_report
class MultiGPUTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g=build("MR9D-3060-PALIT-NV3",max_gpus=4,power_profile="assumed_caps",screen_upper=850)
    def test_expansion(self):
        g=self.g
        self.assertTrue(any(n["platform"]=="H12" and len(n["gpu_offers"])==3 for n in g["nodes"]))
        self.assertFalse(any(n["platform"]=="H12" and len(n["gpu_offers"])==4 for n in g["nodes"]))
        expanded=build(g["base_id"],max_gpus=4,power_profile="assumed_caps",screen_upper=1000)
        self.assertTrue(any(n["platform"]=="H12" and len(n["gpu_offers"])==4 for n in expanded["nodes"]))
        self.assertFalse(any(n["platform"]=="MR9D" and len(n["gpu_offers"])>2 for n in g["nodes"]))
        self.assertTrue(all(n["compatibility"]["scenario_ac_w"][1]<=850 for n in g["nodes"] if not n["compatibility"]["hard_blocks"]))
        self.assertTrue(any(n["compatibility"]["nominal_ac_scenario_w"][1]>1000 and n["compatibility"]["scenario_ac_w"][1]<=1000 for n in expanded["nodes"]))
    def test_resale_integration(self):
        r=optimize(self.g["base_id"],{k:7000 for k in CATEGORIES},ac_upper=850,graph=self.g)
        t=r["goals"]["tier3_h12_destination"]
        self.assertIsNotNone(t);self.assertGreaterEqual(sum(t["target"]["vram_pools_gib"]),48)
        self.assertTrue(any(e["action"]=="migrate_h12" for e in t["steps"]))
        self.assertFalse(t["purchase_ready"]);self.assertIsNone(t["full_tco_rub"])
    def test_native(self):
        d={"nvbandwidth":{"version":"0.10.0","git_version":"abc123","GPU Device list":["0: GPU (private-host)","1: GPU (private-host)"],"testcases":[{"name":"device_to_device_memcpy_write_ce","status":"Passed","bandwidth_matrix":[["N/A","15.5"],["14.2","N/A"]]},{"name":"device_to_device_latency_sm","status":"Waived","waiver_reason":"private-host"}]}}
        x=import_report(d)
        self.assertEqual(x["testcases"][0]["matrix"],[[None,15.5],[14.2,None]])
        self.assertNotIn("private-host",str(x));self.assertIsNone(x["testcases"][0]["aggregate_link_bandwidth_gbs"])
        self.assertIsNone(x["testcases"][1]["matrix"])
        d["nvbandwidth"]["testcases"][0]["bandwidth_matrix"]=[["0"]]
        with self.assertRaises(ValueError):import_report(d)
