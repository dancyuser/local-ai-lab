import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import local_lab
import bom_plan

class PilotTest(unittest.TestCase):
    def test_smoke_success_and_no_native_claim(self):
        answers=iter(["НЕТ","90","E02","НЕИЗВЕСТНО"])
        with patch.object(local_lab,"request",side_effect=lambda *a: {"answer":next(answers),"finish":"stop"}):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["successes"],4)
        self.assertFalse(r["ranking_eligible"])
        self.assertFalse(r["physical_power_measured"])
        self.assertTrue(all("answer" not in x for x in r["rows"]))
    def test_failed_requests_count(self):
        with patch.object(local_lab,"request",side_effect=OSError):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["attempts"],4)
        self.assertEqual(r["successes"],0)
    def test_truncation_not_success(self):
        with patch.object(local_lab,"request",side_effect=lambda *a: {"answer":"НЕТ","finish":"length"}):
            r=local_lab.run(8080,"test","a"*64,"fake","b"*64,1)
        self.assertEqual(r["successes"],0)
    def test_hash_validation(self):
        with self.assertRaises(ValueError):
            local_lab.run(8080,"test","x","fake","b"*64,1)
    def test_sse_usage_and_reasoning(self):
        from unittest.mock import MagicMock
        response=MagicMock()
        response.status=200
        response.__iter__.return_value=iter([
            b'data: {"choices":[{"delta":{"reasoning_content":"thinking"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"90"},"finish_reason":"stop"}]}\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":42,"completion_tokens":2}}\n',
            b'data: [DONE]\n'])
        with patch.object(local_lab.http.client,"HTTPConnection") as c:
            c.return_value.getresponse.return_value=response
            result=local_lab.request(8080,"test","synthetic")
            c.assert_called_once_with("127.0.0.1",8080,timeout=120)
            c.return_value.close.assert_called_once()
        self.assertEqual(result["answer"],"90")
        self.assertEqual(result["actual_prompt_tokens"],42)
        self.assertIsNone(result["cached_tokens"])
        self.assertIsNone(result["native_decode_tps"])
        self.assertGreaterEqual(result["ttft_s"],0)

    def test_bom(self):
        rows=bom_plan.main()
        self.assertEqual(len(rows),8)
        self.assertTrue(all(not x["purchase_ready"] for x in rows))
        self.assertTrue(all(x["planning_low_rub"]<=x["planning_high_rub"] for x in rows))
        self.assertEqual(next(x for x in rows if x["id"]=="X99-3060-64")["scenario_subtotal_rub"],108493)
        self.assertEqual(next(x for x in rows if x["id"]=="MR9D-3060-64-NV3")["planning_low_rub"],87288)
