import sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
import bom_optimizer as b
import hardware_resources as h
import llmfit_import as l
import gguf_metadata as g

class OptimizerTest(unittest.TestCase):
    def test_real_combinations(self):
        r=b.enumerate_boms();self.assertEqual(len(r["candidates"]),70)
        rows={x["id"]:x for x in r["candidates"]}
        x=rows["MR9D-3060-GIGABYTE-NV3"]
        self.assertEqual((x["cost_low_rub"],x["cost_high_rub"]),(87288,93788))
        self.assertEqual(rows["F8D-3060-GIGABYTE-NV3"]["cost_high_rub"],99778)
        self.assertIn("single_socket_policy",rows["F8D-3060-GIGABYTE-NV3"]["hard_blocks"])
        self.assertEqual(x["m02_memory"]["status"],"known_lower_bound_exceeds_pool")
        self.assertIsNone(x["decode_tps_prediction"])
        self.assertTrue(all(not y["purchase_ready"] for y in rows.values()))
        self.assertIn("MR9D-3060-PALIT-NV3",r["planning_frontier"])
        self.assertNotIn("MR9D-3060-GIGABYTE-NV3",r["planning_frontier"])
    def test_pareto_unknown(self):
        rows=[{"id":"a","cost":1,"vram":12},{"id":"b","cost":2,"vram":12},{"id":"c","cost":3,"vram":24},{"id":"d","cost":0,"vram":None}]
        self.assertEqual(b.pareto(rows,{"cost":"min","vram":"max"}),["a","c"])
    def test_dflash_gate(self):
        r=b.enumerate_boms(200000,require_dflash=True)
        x=next(x for x in r["candidates"] if x["id"]=="MR9D-V100-PCIE-NV3")
        self.assertIn("required_dflash_not_offered_in_cited_strata_server",x["hard_blocks"])
        self.assertFalse(x["planning_eligible"])
    def test_upgrade(self):
        r=b.enumerate_boms();u=b.upgrade_options(r,"MR9D-3060-PALIT-NV3")
        a=next(x for x in u if x["to"]=="MR9D-V100-PCIE-NV3" and x["action"]=="add_gpu")
        self.assertEqual(a["vram_pools_gib"],[12,16]);self.assertIsNone(a["aggregate_vram_is_usable"])
        self.assertFalse(a["fit_verified"])
    def test_ddr(self):
        self.assertEqual(h.ddr_ceiling(8,2133),136.512)
        self.assertIsNone(h.ddr_ceiling(4,None))
    def test_llmfit(self):
        s={"total_ram_gb":64,"available_ram_gb":60,"unified_memory":False,"gpu_vram_gb":12,"gpus":[{"name":"GPU","count":2,"vram_gb":12,"free_vram_gb":20,"unified_memory":False,"backend":"CUDA"}]}
        m={"name":"model","run_mode":"moe_offload","estimate_confidence":"estimated","runtime":"llamacpp","fit_level":"good","context_length":32768,"usable_context":8192,"effective_context_length":8192,"memory_required_gb":10,"memory_available_gb":24,"estimate_basis":{"method":"gpu_ddr_offload_roofline"}}
        r=l.import_report({"system":s,"models":[m]},"test")
        self.assertEqual(r["system"]["gpu_groups"][0]["per_card_vram_gib"],12)
        self.assertTrue(r["models"][0]["moe_required_pool_excludes_kv"])
        self.assertIsNone(r["models"][0]["project_measured_tps"])
        m["run_mode"]="MoE"
        with self.assertRaises(ValueError):l.import_report({"system":s,"models":[m]},"test")
    def test_gguf_reader_adapter(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.gguf";p.write_bytes(b"GGUF"+b"x"*100)
            class Reader:
                def __init__(self,p,mode):
                    if mode!="r":raise AssertionError("readonly")
                    self.tensors=[SimpleNamespace(name="t",n_bytes=32,n_elements=64,data_offset=32,tensor_type=SimpleNamespace(name="Q4_K"))]
                def get_field(self,k):return None
            r=g.inspect_set([p],Reader,"mock")
            self.assertEqual(r["tensor_payload_bytes"],32);self.assertIsNone(r["resident_bytes"])
            self.assertFalse(r["split_index_coverage"])
            with self.assertRaises(ValueError):g.inspect_set([p,p],Reader,"mock")
