import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import station_pareto as p


class ParetoTests(unittest.TestCase):
    def test_budget_fronts_match_exhaustive_filter(self):
        import random
        rng = random.Random(99)
        for _ in range(40):
            rows = [dict(id=str(i), rub=rng.randrange(1,72)*5000, vram_gib=rng.choice([12,16,24,32,48]))
                    for i in range(rng.randrange(1,32))]
            result = p.optimize(rows, ("rub","vram_gib"))
            for budget, frontier in result["budgets"].items():
                eligible = [r for r in rows if r["rub"] <= int(budget)]
                expected = [r["id"] for r in eligible if not any(
                    q["rub"] <= r["rub"] and q["vram_gib"] >= r["vram_gib"] and
                    (q["rub"] < r["rub"] or q["vram_gib"] > r["vram_gib"]) for q in eligible)]
                self.assertEqual(frontier,sorted(expected))

    def test_frontiers(self):
        rows = [dict(id=i, rub=cost, vram_gib=v) for i, cost, v in [
            ("a", 100000, 12), ("b", 110000, 16), ("c", 125000, 24),
            ("d", 104000, 12), ("e", 110000, 16), ("f", 60000, None)]]
        result = p.optimize(rows, ("rub", "vram_gib"))
        self.assertEqual(len(result["budgets"]), 11)
        self.assertEqual(result["budgets"]["75000"], [])
        self.assertEqual(result["budgets"]["110000"], ["a", "b", "e"])
        self.assertEqual(result["gains"]["125000"]["improvements"], {"vram_gib": 12})
        self.assertEqual(result["missing"], {"f": ["vram_gib"]})
        self.assertIsNone(p.optimize(rows)["gains"]["110000"]["improvements"])

    def test_directions(self):
        rows = [dict.fromkeys(p.METRICS, 100) | {"id": "base"}]
        for m in p.METRICS:
            rows.append(rows[0] | {"id": m, m: 101 if m in p.MINIMIZE else 99})
        self.assertEqual(p.optimize(rows)["budgets"]["60000"], ["base"])

    def test_reject_invalid_values(self):
        for bad in (True, -1, 0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                p.optimize([dict(id="a", rub=bad)])

    def test_builds(self):
        row = dict(total_rub=99000, parts=dict(gpu="RTX 3060 12GB", gpu2="RTX 3090"),
                   status="unknown", ram_gb=128)
        result = p.from_builds(dict(tier1=[], tier2=[row], eligible=12,
                                    missing_tier1=[], missing_tier2=[]))
        self.assertEqual(result["candidates"][0]["vram_gib"], 36)
        self.assertEqual(result["full"]["budgets"]["100000"], [])
        self.assertTrue(result["capacity"]["budgets"]["100000"])

    def test_reference_prices_and_coverage(self):
        reference, mixed = p.reference_baskets()
        self.assertFalse(mixed["candidates"])
        self.assertFalse(reference["purchase_ready"])
        rows = reference["candidates"]
        self.assertEqual(rows[0]["rub"], 9500 + 6999 * 4 + 11199 + 9099 + 15990 + 20000)
        self.assertTrue(any(len(r["gpu"]) == 2 for r in rows))
        for row in rows:
            self.assertTrue({"board","cpu","ram","psu","cooler","case","ssd","gpu"} <= row["parts"].keys())
            self.assertIn("excluded_from_confirmed_budget",row["unknowns"])
            self.assertFalse(row["purchase_ready"])
            self.assertNotEqual(row["compatibility"], "incompatible")
            lines = row["breakdown"]
            self.assertEqual(len({x["id"] for x in lines}), len(lines))
            self.assertEqual(row["rub"], sum(x["quantity"] * x["unit_rub"] for x in lines))
            if len(row["gpu"]) == 2:
                self.assertEqual(row["ram_gib"], 128)
                self.assertEqual(row["vram_gib"], 24)
                self.assertEqual(row["largest_gpu_gib"], 12)
        self.assertIn("archive-64-3090-NV3", reference["resources"]["budgets"]["250000"])
        self.assertFalse(reference["full"]["budgets"]["350000"])
        self.assertEqual(reference["resources"]["gains"]["110000"]["improvements"], {"ssd_tbw":480})
        self.assertEqual(reference["resources"]["gains"]["125000"]["improvements"],
                         {"ssd_tbw":480, "ram_gib":64})

    def test_substitutions_do_not_fill_live_gaps(self):
        offers = [dict(id="a", parts={"gpu":"RTX 3060 12GB"}, price_rub=35000),
                  dict(id="b", parts={"gpu":"RTX 3060 12GB"}, price_rub=36000),
                  dict(id="c", parts={"ssd":"kc3000-1"}, price_rub=22000)]
        result = p.from_builds(dict(tier1=[],tier2=[],missing_tier1=["case"],missing_tier2=["case"],
                                    eligible=3,offers=offers))
        self.assertFalse(result["candidates"])
        self.assertFalse(result["capacity"]["budgets"]["350000"])
        rows = result["mixed"]["candidates"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["rub"], 9500 + 6999 * 4 + 11199 + 9099 + 22000 + 35000)
        self.assertEqual(rows[-1]["rub"] - rows[1]["rub"], 36000)
        self.assertFalse(p.reference_baskets(offers[:2])[1]["candidates"])
