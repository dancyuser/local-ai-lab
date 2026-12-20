import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from station_hybrid import comparisons, peak_gbps, report, screen


class HybridTests(unittest.TestCase):
    def test_matrix(self):
        data = json.loads(json.dumps(report(), allow_nan=False))
        self.assertEqual(len(data["rows"]), 28)
        self.assertEqual({r["scenario"] for r in data["rows"]}, set("ABCDEFG"))
        self.assertTrue(all(r["measured_tps"] is None for r in data["rows"]))
        self.assertEqual(data["pcie_one_way"][1]["GB_s"], 15.754)
        self.assertEqual(peak_gbps(2, 2400), 38.4)

    def test_channels_and_capacity(self):
        a, b, c = (screen(i, 4096, "dense") for i in "ABC")
        self.assertEqual(a["gpu_layers"], 9)
        self.assertEqual(a["ideal_ram_ms_per_token"], b["ideal_ram_ms_per_token"])
        self.assertGreater(b["ideal_ram_ms_per_token"], c["ideal_ram_ms_per_token"])
        self.assertEqual(c["peak_ram_GB_s"], 204.8)
        self.assertEqual(screen("A", 4096, "dense", extra_cpu_layers=9)["gpu_layers"], 0)

    def test_routing_and_limits(self):
        row = screen("A", 4096, "moe")
        self.assertEqual(row["host_resident_gib"], 31)
        self.assertEqual(row["ram_read_gib_per_token"], 31 / 8)
        self.assertEqual(screen("A", 65536, "moe")["status"], "shared_and_kv_exceed_gpu_budget")
        self.assertEqual(screen("A", 262144, "dense")["status"], "host_budget_exceeded")
        self.assertLess(screen("E", 32768, "dense")["gpu_layers"],
                        screen("F", 32768, "dense")["gpu_layers"])
        with self.assertRaises(ValueError):
            screen("A", 0, "dense")

    def test_external_rows_do_not_label_scenarios(self):
        data = report()
        self.assertFalse(data["purchase_ready"])
        rows = data["external_measurements"]
        self.assertTrue(all("scenario" not in r and r["source_url"].startswith("https://")
                            and r["decode_tps"] > 0 for r in rows))
        self.assertEqual(sum("snapshot" in r for r in rows), 12)
        self.assertEqual({r["kind"] for r in rows if r["mode"] == "hybrid"}, {"moe", "dense"})
        self.assertEqual({r["mode"] for r in rows}, {"cpu", "zero_gpu_layers", "hybrid", "gpu"})
        for name, count in (("xeon_dense", 3), ("strata_x99", 3), ("intel_3060_server", 2)):
            self.assertEqual(sum(r["series"] == name for r in rows), count)

    def test_decode_controls_and_withdrawal(self):
        rows = report()["external_measurements"]
        layers = {r["run"]: r for r in rows if r["series"] == "epyc_layers"}
        self.assertEqual(layers["ngl0"]["mode"], "zero_gpu_layers")
        self.assertEqual(layers["ngl0"]["decode_tps"], 8.97)
        self.assertEqual(layers["ngl4"]["decode_tps"], 9.23)
        self.assertEqual(layers["disabled"]["gpu_count"], 0)
        bench = [r for r in rows if r["series"] == "intel_3060_moe"]
        self.assertEqual({r["cpu_moe_layers"] for r in bench}, {24, 32})
        self.assertTrue(all("prompt_tokens" not in r for r in bench))
        server = [r for r in rows if r["series"] == "intel_3060_server"]
        self.assertEqual([(r["prompt_tokens"], r["context_limit"]) for r in server],
                         [(7936, 8192), (16128, 16384)])

    def test_within_series_only(self):
        rows = report()["external_measurements"]
        pairs = comparisons(rows)
        changes = {p["variant"]: p["decode_change_pct"] for p in pairs if p["series"] == "epyc_dense"}
        self.assertLess(changes["ffn-0"], 0)
        self.assertGreater(changes["ffn-4096"], 0)
        base, variant = [r for r in rows if r["series"] == "epyc_dense"][:2]
        for key, value in (("series", "other"), ("quant", "Q8"), ("depth_tokens", 4096),
                           ("evidence", "author_estimate"), ("engine_commit", "other")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                comparisons([base, {**variant, key: value}])
