import json
import unittest

from scripts.station_memory import calculate, cell, report


class StationMemoryTest(unittest.TestCase):
    def test_matrix(self):
        rows = json.loads(json.dumps(report()))["matrix"]
        self.assertEqual(len(rows), 5)
        for row in rows:
            self.assertEqual(len(row["models"]), 5)
            for x in row["models"].values():
                self.assertIsNone(x["runtime_compatible"])
                self.assertFalse(x["purchase_ready"])
                if x["max_context"]:
                    self.assertGreaterEqual(min(x["headroom_bytes"].values()), 0)

    def test_cache_and_quant(self):
        def totals(**kw):
            allocation = calculate("8B", [12], 64, 4096, **kw)["bytes_by_component"]
            return {key: sum(values.values()) for key, values in allocation.items()}
        self.assertEqual(totals(streams=2)["kv"], 2 * 4096 * 36 * 4096)
        self.assertEqual(totals(streams=2, kv_bytes=1)["kv"], totals()["kv"])
        self.assertGreater(totals(quant="Q8_est")["weights"], totals()["weights"])

    def test_moe_and_pool_limits(self):
        x = calculate("120B", [2, 24], 128, 8192)
        self.assertEqual(x["layers_by_pool"]["gpu0"], 0)
        self.assertEqual(sum(x["layers_by_pool"].values()), 36)
        self.assertGreater(sum(x["bytes_by_component"]["weights"].values()), 70 * 10**9)
        self.assertEqual(x["placement"], "hybrid")
        self.assertIsNone(cell("120B", [12], 64)["max_context"])
        self.assertEqual(cell("8B", [24], 64)["max_gpu_context"], 40960)

    def test_limits(self):
        for options in ({"streams": 0}, {"gpu_buffer_mib": -1}, {"kv_bytes": True}):
            with self.assertRaises(ValueError):
                calculate("8B", [12], 64, 4096, **options)
        with self.assertRaises(ValueError):
            calculate("8B", [12], 64, 40961)
