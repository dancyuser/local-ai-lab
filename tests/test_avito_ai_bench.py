import sys
import json
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_ai_bench import EXTERNAL, benchmark_markdown, measurements
from avito_bench_import import CARDS, extract
from avito_publish import validate_station


class BenchmarkTest(unittest.TestCase):
    def test_external_snapshot(self):
        rows = [json.loads(line) for line in EXTERNAL.read_text(encoding="utf8").splitlines()]
        self.assertEqual(2 * len(CARDS) + 12, len(rows))
        keys = set()
        for row in rows:
            data = row["data"]
            self.assertRegex(row["normalized_sha256"], "^[0-9a-f]{64}$")
            self.assertTrue(data["original_url"].startswith("https://github.com/"))
            key = (row["repository"], row["source_line"])
            self.assertNotIn(key, keys)
            keys.add(key)
            self.assertGreater(data["metrics"][0]["value"], 0)
            self.assertGreater(data["metrics"][0]["prefill_tps"], 0)
        with self.assertRaises(ValueError):
            extract("", "", "")

    def test_gpu_variants_and_protocols(self):
        scores = {r["flash_attention"]: r for r in measurements("NVIDIA GeForce RTX 3060")
                  if r["model"] == "Llama 2 7B"}
        self.assertEqual(scores[False]["metric"]["value"], 75.57)
        self.assertEqual(scores[True]["metric"]["value"], 76.92)
        self.assertNotIn("actual_tokens", scores[True]["metric"])
        self.assertFalse(list(measurements("RTX 3060", vram=8)))
        self.assertTrue(any(r["cpu_sockets"] == 2 for r in measurements("RTX 3060", 2)))
        ada = list(measurements("RTX 4060 Ti"))
        self.assertTrue(all(r["gpus"][0]["vram_gib"] == 16 for r in ada))
        self.assertEqual(len([r for r in ada if r["engine"] == "Basalt-Ada"]), 9)
        self.assertFalse(any(r["model"] == "Llama 2 7B" for r in ada))
        self.assertTrue(any(r["model"] == "Qwen3.6-27B" for r in measurements("RTX 5060 Ti")))

    def test_safe_publication(self):
        for gpu in ("RTX 3060", "RTX 4060 Ti", "RTX 5060 Ti", "RTX 3090", "RTX A4000",
                    "RTX A4500", "RTX A5000"):
            report = benchmark_markdown(gpu)
            self.assertIn("Внешние замеры", report)
            validate_station(report)

    def test_exact_topology(self):
        rows = list(measurements("rtx-3090", 2))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual([24, 24], [g["vram_gib"] for g in row["gpus"]])
            self.assertEqual("decode", row["metric"]["metric"])
            self.assertTrue(row["revision"] and row["blob_sha"])
            self.assertTrue(row["snapshot"].startswith("../benchmarks/community/snapshots/"))
        self.assertFalse(list(measurements("309", 2)))
        self.assertFalse(list(measurements("RTX 3090", 99)))

    def test_report_scope(self):
        report = benchmark_markdown("RTX 3090", 2)
        self.assertIn("Внешние замеры", report)
        self.assertNotIn("https:", report)
        self.assertIn("нет", benchmark_markdown("unknown"))
