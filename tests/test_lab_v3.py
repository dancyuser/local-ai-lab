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
        self.assertEqual(len(rows),19)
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
    def test_plan_and_gate(self):
        a={k:"fixed" for k in ce.CONTROLS}
        a.update(model_artifact_sha256="a"*64,workload_sha256="b"*64,actual_prompt_tokens=4096,output_cap=128,concurrency=1)
        b={**a,"power_policy":"different"}
        p=ce.plan(a,b,"power_policy")
        self.assertEqual(sorted(x["order"] for x in p["blocks"]),["AB","AB","BA","BA"])
        with self.assertRaises(ValueError):ce.plan(a,{**b,"runtime_build":"different"},"power_policy")
        rows=[{"block":i,"arm":arm,"plan_sha256":p["plan_sha256"],"controls_sha256":ce.stable(p["conditions"][arm]),"status":"complete","quality":1,"native_decode_tps":10 if arm=="A" else 12} for i in range(4) for arm in ("A","B")]
        self.assertAlmostEqual(ce.evaluate(p,rows,"native_decode_tps")["median_b_over_a"],1.2)
        rows[0]["quality"]=.1
        self.assertIsNone(ce.evaluate(p,rows,"native_decode_tps")["median_b_over_a"])
        with self.assertRaises(ValueError):ce.evaluate(p,rows[:-1],"native_decode_tps")
