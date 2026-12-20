import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_ai_bench import benchmark_markdown, measurements


class BenchmarkTest(unittest.TestCase):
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
