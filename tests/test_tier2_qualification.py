import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
from upgrade_graph import build
from lifecycle_optimizer import optimize,CATEGORIES
from tier2_extensions import offer_review
import benchmark_campaign as bc
class QualificationTest(unittest.TestCase):
    def test_pro_and_225(self):
        g=build("MR9D-3060-PALIT-NV3",max_gpus=2,tier2_only=True,include_h12=True,extended=True,power_profile="assumed_225w_3090",screen_upper=850)
        self.assertTrue(any(n["gpu_offers"]==["3090","3090"] for n in g["nodes"]))
        self.assertTrue(any(n["gpu_offers"]==["A5000","A5000"] for n in g["nodes"]))
        self.assertTrue(any(n["storage_tb"]==4 for n in g["nodes"]))
        r=optimize(g["base_id"],{k:7000 for k in CATEGORIES},graph=g,include_target_paths=True)
        self.assertTrue(any(p["target"]["gpu_offers"]==["A5000","A5000"] for p in r["tier2_target_paths"]))
        self.assertTrue(any(p["target"]["storage_tb"]==4 for p in r["tier2_target_paths"]))
        self.assertTrue(any(x["offer"]=="AV-354" and "reason" in x for x in offer_review()))
    def spec(self):
        t=bc.template();v={**t["variants"][0],"exact_host_id":"local-A","runtime_build":"llama.cpp-test","artifact_manifest_sha256":"a"*64,"config_sha256":"b"*64}
        return {"schema":1,"kind":"bound_input","variants":[v,{**v,"id":"B","exact_host_id":"local-B","platform":"SP3"}],"contexts_tokens":[32768],"repeats":3}
    def raw(self):
        waves=[]
        for i in range(3):
            for m in ("fresh","repeat"):
                start=10+len(waves)*3
                row={"token_ids_sha256":str(i)*64,"target_prompt_tokens":32768,"status":"complete","success":True,"normal_finish":True,"actual_prompt_tokens_reported":32768,"context_count_matches_no_truncation":True,"recall":1,"precision":1,"invented_or_wrong":0,"native_fresh_prompt_tokens":32768 if m=="fresh" else 1,"native_prefill_tps":1000,"native_decode_tps":40,"ttft_s":2,"total_s":2,"completion_tokens":8}
                waves.append({"repeat":i,"cache_mode_requested":m,"concurrency_requested":1,"request_start_unix_s":start,"request_end_unix_s":start+2,"rows":[row]})
        return {"schema":3,"kind":"exact_token_id_synthetic_retrieval","backend":"llama.cpp","artifact_manifest":{"manifest_sha256":"a"*64},"config_sha256":"b"*64,"engine_declared":"llama.cpp-test","window_tokens_declared":33000,"waves":waves}
    def test_campaign(self):
        t=bc.template();self.assertEqual(len(t["variants"]),9)
        with self.assertRaises(ValueError):bc.bind(t)
        p=bc.bind(self.spec());bc.checked_plan(p)
        samples=[(i,100) for i in range(9,30)]
        a,b=[bc.reconcile(c,self.raw(),samples,2,"m") for c in p["cases"]]
        self.assertTrue(a["fresh_screen_pass"]);self.assertEqual(a["fresh_median_wall_joules"],200)
        self.assertEqual(len(bc.comparison(p,[a,b])["comparisons"]),1)
        self.assertFalse(a["training_eligible"])
        r=bc.reconcile(p["cases"][0],self.raw(),None,2,"m")
        self.assertFalse(r["fresh_screen_pass"]);self.assertIsNone(r["fresh_medians"])
        bad=self.raw();bad["waves"][0]["rows"][0]["native_fresh_prompt_tokens"]=12
        self.assertFalse(bc.reconcile(p["cases"][0],bad,samples,2,"m")["fresh_screen_pass"])
        bad=self.raw();bad["waves"][1]["rows"][0]["token_ids_sha256"]="c"*64
        with self.assertRaises(ValueError):bc.reconcile(p["cases"][0],bad,samples,2,"m")
