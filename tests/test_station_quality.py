import base64
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import station_quality as q


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.run_data = dict(version=q.VERSION, model="synthetic", quant="Q4", engine="fixture",
                             station="fixture", answers={k: v for k, (_, v) in q.suite().items()})

    def test_baseline(self):
        self.assertIsNone(q.report()["quality"])
        self.assertEqual(len(q.report()["scenarios"]), 10)
        self.assertEqual(q.evaluate(self.run_data)["quality"], 1)
        json.dumps(q.report(), allow_nan=False)

    def test_export(self):
        tasks = q.prompts()["tasks"]
        self.assertEqual(q.prompts()["tasks"], tasks)
        self.assertTrue(base64.b64decode(tasks["pdf"]["base64"]).endswith(b"%%EOF\n"))
        self.assertTrue(base64.b64decode(tasks["vision"]["base64"]).startswith(b"\x89PNG"))
        self.assertEqual(set(tasks["audit"]), {"prompt"})

    def test_partial_and_strict(self):
        self.run_data["answers"]["audit"]["implemented_proven"] = 0
        del self.run_data["answers"]["long_4096"]
        result = q.evaluate(self.run_data)
        self.assertEqual(result["missing"], ["long_4096"])
        self.assertEqual(result["scores"]["audit"], 0)
        self.assertAlmostEqual(result["quality"], (8 + 2/3) / 10)

    def test_invalid(self):
        for value in (-1, True, float("inf"), "unknown"):
            with self.assertRaises(ValueError):
                q.evaluate(dict(self.run_data, metrics={"energy_wh": value}))
        with self.assertRaises(ValueError):
            q.evaluate(dict(self.run_data, version="old"))
