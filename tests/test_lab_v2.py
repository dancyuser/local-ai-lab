import sys
import unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import hardware_inventory as hw
import memory_feasibility as mem
import lab_v2 as lab

class LabV2Test(unittest.TestCase):
    def test_gpu_query(self):
        with patch.object(hw,"command",return_value="0, GPU, 12288, 123.4, 1, 8, 4, 16"):
            x=hw.gpu_query(hw.GPU_FIELDS)[0]
            self.assertEqual(x["memory.total"],12288)
            self.assertEqual(x["pcie.link.gen.current"],1)
        with patch.object(hw,"command",return_value=None):
            self.assertIsNone(hw.gpu_query(hw.GPU_FIELDS))
        self.assertIsNone(hw.number("N/A"))
    def test_bounds(self):
        with self.assertRaises(ValueError):hw.collect(3601,1)
        with self.assertRaises(ValueError):lab.run("llama.cpp",8080,"x","x","a"*64,"b"*64,50,131072,1)
    def test_memory_registry(self):
        s=mem.registry_scenario("IQ2_S",262144,"int8",12,64,"q8")
        x=mem.evaluate(s)
        self.assertEqual(x["known_bytes_by_pool"]["gpu0"],11880000000+262144*10560)
        self.assertEqual(x["status"],"known_lower_bound_exceeds_pool")
        self.assertEqual(mem.evaluate(mem.registry_scenario("IQ2_S",262144,"int8",24,64,"q8"))["status"],"indeterminate")
    def test_no_pooling_and_conservation(self):
        s=mem.registry_scenario("IQ2_S",262144,"int8",12,64,"q8")
        s["pools_bytes"]["gpu1"]=12*mem.GIB
        self.assertEqual(mem.evaluate(s)["status"],"known_lower_bound_exceeds_pool")
        s["components"][0]["placement_bytes"]={"gpu0":1}
        with self.assertRaises(ValueError):mem.evaluate(s)
    def test_gold(self):
        self.assertTrue(lab.assess('["E093","E017"]')["success"])
        self.assertEqual(lab.assess('["E093","E999"]')["recall"],.5)
        self.assertFalse(lab.assess('["E093","E093"]')["format_ok"])
        self.assertFalse(lab.assess('not JSON')["success"])
    def test_llama_stream(self):
        response=[b'data: {"content":"[\\"E017\\",\\"E093\\"]","stop":false}\n',
                  b'data: {"stop":true,"stop_type":"eos","tokens_evaluated":3,"truncated":false,"tokens_cached":0,"timings":{"prompt_n":3,"prompt_ms":1,"predicted_n":8,"predicted_ms":4}}\n']
        c=MagicMock()
        with patch.object(lab,"tokenize",return_value=[1,2,3]),patch.object(lab,"post",return_value=(c,response)):
            x=lab.adapter("llama.cpp",8080,"test","test",256)
        self.assertTrue(x["success"])
        self.assertTrue(x["context_count_matches_no_truncation"])
        self.assertEqual(x["native_decode_tps"],2000)
        c.close.assert_called_once()
    def test_ollama_stream(self):
        response=[b'{"response":"[\\"E017\\",\\"E093\\"]","done":false}\n',
                  b'{"done":true,"done_reason":"stop","prompt_eval_count":10,"prompt_eval_cached_count":2,"prompt_eval_duration":1000000000,"eval_count":8,"eval_duration":2000000000}\n']
        with patch.object(lab,"post",return_value=(MagicMock(),response)):
            x=lab.adapter("ollama",11434,"test","test",256)
        self.assertTrue(x["success"])
        self.assertIsNone(x["context_count_matches_no_truncation"])
        self.assertEqual(x["native_prefill_tps"],8)
        self.assertEqual(x["native_decode_tps"],4)
    def test_ollama_unknown_cache(self):
        response=[b'{"done":true,"done_reason":"stop","response":"[]","prompt_eval_count":10,"prompt_eval_duration":1000000000}\n']
        with patch.object(lab,"post",return_value=(MagicMock(),response)):
            x=lab.adapter("ollama",11434,"test","test",256)
        self.assertIsNone(x["native_prefill_tps"])
        self.assertFalse(x["success"])
    def test_incomplete_stream(self):
        with patch.object(lab,"post",return_value=(MagicMock(),[b'{"response":"text"}\n'])):
            with self.assertRaises(ValueError):lab.adapter("ollama",11434,"test","test",256)
