import sys,tempfile,unittest,json,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import community
import performance_prediction as p
import architecture_memory as m
import llama_bench_import as lb

class PredictionTest(unittest.TestCase):
    def test_real_corpus(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"db.sqlite";out=Path(d)/"out"
            community.build(community.BASE/"snapshots",db)
            s=p.build(db,out)
            self.assertEqual(s["metrics"],9451)
            self.assertEqual(s["runs"],1073)
            self.assertEqual(s["training_eligible"],0)
            self.assertEqual(s["known_v100_lab_groups"],1)
            self.assertEqual((out/"training.jsonl").read_text(),"")
            self.assertGreater(s["context_curves"],0)
            self.assertGreater(s["basalt_cohorts"],0)
    def test_leakage_transitive(self):
        def run(i,s,url,c=None):
            return {"id":i,"system_id":s,"source_id":"x","permalink":url,"metadata":json.dumps({"campaign_id":c})}
        rows=[run("a","s1","https://example.com/a"),run("b","s2","https://example.com/a?utm_source=x","c"),run("c","s3","https://example.com/b","c"),run("d","s4","https://example.com/d")]
        g=p.groups(rows,{})
        self.assertEqual(g["a"],g["c"])
        self.assertNotEqual(g["a"],g["d"])
    def test_known_lab(self):
        rows=[{"id":str(i),"system_id":str(i),"source_id":"v100-vllm-matrix","permalink":f"https://example.com/{i}","metadata":"{}"} for i in range(5)]
        self.assertEqual(len(set(p.groups(rows,{}).values())),1)
    def test_group_baseline(self):
        common={k:"same" for k in p.COHORT}
        rows=[{**common,"basalt_descriptive_eligible":True,"value":v,"leakage_group":g} for g,v in [("a",10),("a",10),("b",10),("c",10)]]
        r=p.grouped_baseline(rows)[0]
        self.assertEqual(r["groups"],3)
        self.assertEqual(r["estimate"],10)
        self.assertIsNone(p.grouped_baseline(rows[:-1])[0]["estimate"])
        rows[-1]["value"]=100
        self.assertIsNone(p.grouped_baseline(rows)[0]["estimate"])
    def test_context(self):
        curve={"points":[[100,10],[200,20],[400,30]],"status":"descriptive_screen_pass"}
        self.assertAlmostEqual(p.predict_context(curve,200)["estimate"],20)
        self.assertIsNone(p.predict_context(curve,401)["estimate"])
        curve["status"]="abstain_high_error"
        self.assertIsNone(p.predict_context(curve,200)["estimate"])
    def test_roofline(self):
        r=p.roofline([{"name":"mem","unit":"byte","demand_per_output_token":9e9,"capacity_per_s":300e9,"capacity_basis":"nominal"},{"name":"compute","unit":"flop","demand_per_output_token":28e9,"capacity_per_s":20e12,"capacity_basis":"assumed"}])
        self.assertAlmostEqual(r["ideal_overlap_modeled_tps"],33.3333333333)
        self.assertEqual(r["dominant_modeled_resource"],"mem")
        self.assertIsNone(r["prediction"])
        self.assertFalse(p.roofline([{"name":"x","unit":"byte","demand_per_output_token":None,"capacity_per_s":1,"capacity_basis":"nominal"}])["complete"])
    def test_memory(self):
        self.assertEqual(m.moe_payload(35_000_000_000,3_000_000_000,4)["all_weights_hypothetical_bytes"],17_500_000_000)
        x=m.qwen_main_kv(262144,2,"int8")
        self.assertEqual(x["main_kv_bytes"],262144*2*10560)
        self.assertIsNone(x["complete_memory_requirement_bytes"])
    def test_llama_bench_modes(self):
        rows=lb.import_rows([{"n_prompt":512,"n_gen":0,"avg_ts":100,"model_filename":"private"},{"n_prompt":0,"n_gen":128,"avg_ts":10,"n_depth":4096},{"n_prompt":512,"n_gen":128,"avg_ts":50}])
        self.assertEqual([x["mode"] for x in rows],["pp","tg","pg"])
        self.assertEqual(rows[1]["native_decode_tps"],10)
        self.assertIsNone(rows[2]["native_decode_tps"])
        self.assertNotIn("model_filename",rows[0])
        self.assertIsNone(rows[1]["actual_prompt_tokens"])
        with self.assertRaises(ValueError):lb.import_rows([{"n_prompt":0,"n_gen":0,"avg_ts":50}])
