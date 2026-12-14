import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
from upgrade_graph import build
from lifecycle_optimizer import optimize,CATEGORIES
from tier2_evidence import identity,summarize
class Tier2Test(unittest.TestCase):
    def test_policy(self):
        g=build("MR9D-3060-PALIT-NV3",max_gpus=2,include_h12=True,tier2_only=True,power_profile="assumed_caps",screen_upper=850)
        self.assertTrue(any(n["platform"]=="H12" for n in g["nodes"]))
        self.assertTrue(all(len(n["gpu_offers"])<=2 and n["storage_tb"]<=4 for n in g["nodes"]))
        self.assertFalse(any(k.startswith("tier3") for k in g["goals"]))
        p=optimize(g["base_id"],{k:7000 for k in CATEGORIES},graph=g,include_target_paths=True)
        self.assertTrue(p["tier2_target_paths"])
        self.assertTrue(all(len(x["target"]["gpu_offers"])==2 for x in p["tier2_target_paths"]))
        self.assertFalse(any(k.startswith("tier3") for k in p["goals"]))
        self.assertTrue(any(x["target"]["platform"]=="H12" for x in p["tier2_target_paths"]))
    def test_alias(self):
        self.assertEqual(identity({"name":"NVIDIA GeForce RTX 3090","vram_gib":24}),"H01")
        self.assertIsNone(identity({"name":"RTX 3090 Ti","vram_gib":24}))
        self.assertIsNone(identity({"name":"Tesla V100 SXM2","vram_gib":16}))
        self.assertIsNone(identity({"name":"RTX 4060 Ti","vram_gib":8}))
        self.assertEqual(identity({"name":"Tesla V100-PCIE-16GB","vram_gib":16}),"H121")
    def test_evidence_pair(self):
        r={"gpu_count":2,"devices":[{"name":"RTX 3060","vram_gib":12}]*2,"run_id":"r","leakage_group":"g","status":"reported","evidence_class":"B","cache_state":"fresh","actual_tokens":32768,"field_blockers":[],"metric":"decode","unit":"tok/s","value":10,"workload":"w","training_eligible":False}
        for k in ("source_id","source_path","source_revision","source_blob_sha","permalink","cpu","ram_gib","model","quant","kv","engine","engine_version","commit_sha"):r[k]=None
        s=summarize([r,{**r,"metric":"prefill","value":100},{**r,"workload":"warm","cache_state":"warm"}])
        v=s["pairs"]["H10+H10"]
        self.assertEqual(v["runs"],1);self.assertEqual(len(v["paired_fresh_32ki_plus_arms"]),1)
        self.assertEqual(v["strict_training_rows"],0)
