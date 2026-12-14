import sys
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import model_requirements as m
import runtime_matrix as rm
import controlled_experiments as ce
import lab_v3 as lab
import meter_energy as meter
import native_reports as nr

class V3Test(unittest.TestCase):
    def test_artifact_header_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a.safetensors"
            h=json.dumps({"x":{"shape":[2],"dtype":"F16","data_offsets":[0,4]}}).encode()
            p.write_bytes(len(h).to_bytes(8,"little")+h+b"1234")
            x=m.inspect([p])
            self.assertEqual(x["tensor_payload_bytes"],4)
            self.assertEqual(x["files"][0]["stored_tensor_elements"],2)
            self.assertIsNone(x["resident_bytes"])
            with self.assertRaises(ValueError):m.inspect([p,p])
            p.write_bytes(len(h).to_bytes(8,"little")+h+b"12345")
            with self.assertRaises(ValueError):m.inspect([p])
    def test_kv(self):
        c={"num_hidden_layers":32,"num_attention_heads":32,"num_key_value_heads":8,"hidden_size":4096}
        self.assertEqual(m.kv_bytes(c,32768,1,"fp16",True),4294967296)
        self.assertIsNone(m.kv_bytes(c,32768,1,"fp16"))
        self.assertIsNone(m.kv_bytes({**c,"layer_types":["linear_attention"]},32768,1,"fp16",True))
    def test_placement(self):
        rows=m.placements(16*m.GIB,2*m.GIB,32768,[12,8],64)
        self.assertEqual(rows[0]["result"]["status"],"known_lower_bound_exceeds_pool")
        self.assertEqual(rows[2]["result"]["status"],"indeterminate")
        self.assertEqual(sum(rows[2]["scenario"]["components"][0]["placement_bytes"].values()),16*m.GIB)
        self.assertIsNone(rows[2]["result"]["runtime_compatible"])
    def test_matrix(self):
        rows=rm.load()
        self.assertEqual(len(rows),25)
        x=rm.query(rows,"E03","DFlash2","M02","CUDA","sm_70")
        self.assertEqual(x["matches"][0]["state"],"not_offered_in_documented_server")
        self.assertEqual(rm.query(rows,"E03","DFlash2","M02","CUDA","sm_75")["matches"][0]["state"],"documented_conditional")
        self.assertEqual(rm.query(rows,"E03","DFlash2","M02","CUDA")["status"],"unknown")
        self.assertIsNone(x["runtime_compatible"])
    def test_exact_tokens(self):
        def tok(s,b):return ([1] if b else [])+[ord(x) for x in s]
        for n in (4096,32768,1048576):
            ids,pos=lab.exact_tokens(tok,n,"0")
            self.assertEqual(len(ids),n)
            self.assertEqual(ids[pos["e1_start"]:pos["e1_start"]+5],[ord(x) for x in "\nE017"])
            self.assertEqual(ids[pos["e2_start"]:pos["e2_start"]+5],[ord(x) for x in "\nE093"])
    def test_wave_guard(self):
        with self.assertRaises(ValueError):lab.run(8080,"m","e",{},"a",32768,65536,1,2)
        with self.assertRaises(ValueError):lab.run(8080,"m","e",{},"a",4096,4096,1)
    def test_wave_mock(self):
        with patch.object(lab.hw,"inventory",return_value={}),patch.object(lab.hw,"sample",return_value={"wall_w":None}),patch.object(lab.lab_v2,"tokenize",side_effect=lambda p,s,b:[ord(x) for x in s]),patch.object(lab.lab_v2,"adapter",return_value={"success":True,"completion_tokens":8}):
            r=lab.run(8080,"m","e",{},"a",4096,8192,1,2,True)
        self.assertEqual(len(r["waves"]),2)
        self.assertEqual(r["waves"][0]["successes"],2)
        self.assertFalse(r["ranking_eligible"])
    def test_wave_energy(self):
        r={"schema":3,"waves":[{"repeat":0,"cache_mode_requested":"fresh","request_start_unix_s":1,"request_end_unix_s":3,"rows":[{"success":True},{"success":False}]}]}
        result=meter.annotate_waves(r,[(0,100),(2,100),(4,100)],2,"meter")
        self.assertEqual(result["rows"][0]["ac_joules_per_success"],200)
        self.assertEqual(result["rows"][0]["attempts"],2)
        r["waves"]*=2
        with self.assertRaises(ValueError):meter.annotate_waves(r,[(0,100),(4,100)],4,"meter")
    def test_native_reports(self):
        row={"label":"tokens-1","request_sha256":"a"*64,"expected_prompt_tokens":100,"engine":{"prompt_tokens":100,"reused":20,"engine_generated":10,"prompt_ms":40,"decode_ms":100},"text":"private"}
        x=nr.strata([row])["rows"][0]
        self.assertEqual(x["native_prefill_tps"],2000)
        self.assertEqual(x["native_decode_tps"],100)
        self.assertNotIn("text",x)
        with self.assertRaises(ValueError):nr.strata([row,row])
        row["engine"].pop("reused")
        self.assertIsNone(nr.strata([row])["rows"][0]["native_prefill_tps"])
        b=nr.basalt({"preset":"community-1","decode_tps":50,"configured_context_tokens":61709,"submitter":"private"})
        self.assertIsNone(b["actual_prompt_tokens"])
        self.assertNotIn("submitter",b)
    def test_plan_and_gate(self):
        a={k:"fixed" for k in ce.CONTROLS}
        a.update(model_artifact_sha256="a"*64,workload_sha256="b"*64,actual_prompt_tokens=4096,output_cap=128,concurrency=1)
        b={**a,"power_policy":"different"}
        p=ce.plan(a,b,"power_policy")
        self.assertEqual(sorted(x["order"] for x in p["blocks"]),["AB","AB","BA","BA"])
        with self.assertRaises(ValueError):ce.plan(a,{**b,"runtime_build":"different"},"power_policy")
        rows=[{"block":b["block"],"arm":arm,"plan_sha256":p["plan_sha256"],"controls_sha256":ce.stable(p["conditions"][arm]),"status":"complete","quality":1,"native_decode_tps":10 if arm=="A" else 12,"actual_prompt_tokens":4096,"start_unix_s":4*b["block"]+2*j,"end_unix_s":4*b["block"]+2*j+1} for b in p["blocks"] for j,arm in enumerate(b["order"])]
        self.assertAlmostEqual(ce.evaluate(p,rows,"native_decode_tps")["median_b_over_a"],1.2)
        rows[0]["quality"]=.1
        self.assertIsNone(ce.evaluate(p,rows,"native_decode_tps")["median_b_over_a"])
        with self.assertRaises(ValueError):ce.evaluate(p,rows[:-1],"native_decode_tps")
