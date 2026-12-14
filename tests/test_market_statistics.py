import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import market_watch as mw
import market_scan as scan
import market_statistics as stats


class StatisticsTest(unittest.TestCase):
    p = mw.policy()
    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)

    def row(self, i, at, price=100, **kw):
        return {"url": f"https://www.avito.ru/test/fake_gpu_{9000000000+i}",
                "observed_at": at, "target": "3090-24", "sku_key": "rtx3090-24gb",
                "region": "spb", "condition": "used", "identity": "exact",
                "availability": "listed", "price_rub": price, "price_basis": "unit",
                "quantity": 1, "delivery_rub": 10, "extras_rub": 0,
                "flags": [], **kw}

    def cycle(self, day, hour, specs, status="complete"):
        prefix = f"2026-12-{day:02}T{hour:02}"
        rows = [self.row(i, prefix + ":02:00Z", **kw) for i, kw in specs]
        return {"schema": 1, "started_at": prefix + ":00:00Z",
                "finished_at": prefix + ":05:00Z",
                "coverage": [{"target": t["id"], "status": status if t["id"] == "3090-24" else "not_run",
                              "normalized_rows": sum(r["target"] == t["id"] for r in rows)}
                             for t in self.p["targets"]], "observations": rows}

    def test_quantiles_and_small_sample(self):
        self.assertEqual(stats.quantile([10, 20, 30, 40, 50], 10), 14)
        self.assertEqual(stats.quantile([10, 20, 30, 40, 50], 90), 46)
        self.assertIsNone(stats.distribution([10, 20], 5)["p50"])
        self.assertEqual(stats.distribution([10, 20, 30, 40, 50], 5)["p50"], 30)

    def test_distinct_and_refresh(self):
        a = self.cycle(5, 10, [(i, {}) for i in range(1, 6)])
        b = self.cycle(15, 10, [(i, {}) for i in range(1, 6)])
        r = stats.build_report([a, b, b], self.p, self.now)
        g = r["cohorts"][0]
        self.assertEqual(r["cycles_total"], 2)
        self.assertEqual(g["distinct_listings"], 5)
        self.assertEqual(g["asking_total_rub"]["p50"], 100)
        self.assertEqual(g["observed_span_hours"]["p50"], 240)
        self.assertNotIn(b"9000000001", scan.packed(r))
        self.assertNotIn(b"avito.ru", scan.packed(r))

    def test_separate_cohorts_and_exclusions(self):
        a = self.cycle(15, 10, [(1, {}), (2, {"region": "other_rf"}),
            (3, {"condition": "new"}), (4, {"quantity": 2}),
            (5, {"flags": ["modified"]}), (6, {"flags": ["known_fault"]}),
            (7, {"identity": "ambiguous"}), (8, {"flags": ["bundle_contents_unknown"]}),
            (9, {"delivery_rub": None}), (10, {"availability": "removed"})])
        r = stats.build_report([a], self.p, self.now)
        self.assertEqual(r["eligible_distinct_listings"], 5)
        self.assertEqual(len(r["cohorts"]), 4)
        self.assertEqual(r["exclusions_nonexclusive"]["modified"], 1)
        self.assertEqual(r["exclusions_nonexclusive"]["hard_risk"], 1)
        self.assertEqual(r["exclusions_nonexclusive"]["ambiguous_bundle"], 1)
        self.assertEqual(sum(g["unknown_delivered_count"] for g in r["cohorts"]), 1)
        self.assertTrue(all(g["asking_total_rub"]["p50"] is None for g in r["cohorts"]))

    def test_paired_and_cross_section(self):
        a = self.cycle(8, 10, [(i, {}) for i in range(1, 6)])
        b = self.cycle(15, 10, [(i, {"price": 80}) for i in range(1, 6)])
        r = stats.build_report([a, b], self.p, self.now)
        g = r["cohorts"][0]
        change = g["historical_comparisons"]["7"]
        self.assertEqual(change["cross_section_median_change_pct"], -20)
        self.assertEqual(change["matched_listings"], 5)
        self.assertEqual(change["matched_change_pct"]["p50"], -20)
        self.assertIsNone(g["historical_comparisons"]["14"]["cross_section_median_change_pct"])

    def test_stale_and_failed_scan(self):
        a = self.cycle(5, 10, [(1, {})])
        b = self.cycle(15, 10, [], status="captcha")
        r = stats.build_report([a, b], self.p, self.now)
        self.assertEqual(r["eligible_distinct_listings"], 0)
        self.assertEqual(r["exclusions_nonexclusive"]["stale"], 1)
        self.assertEqual(r["coverage_recent"]["3090-24"]["captcha"], 1)
        self.assertFalse(r["optimizer_promotion"])

    def test_lot_delivery_and_partial(self):
        a = self.cycle(15, 10, [(i, {"price_basis": "unit" if i % 2 else "lot",
                                    "quantity": 2, "price": 100 if i % 2 else 200,
                                    "delivery_rub": None if i == 1 else 10})
                                  for i in range(1, 6)], status="partial")
        r = stats.build_report([a], self.p, self.now)
        g = r["cohorts"][0]
        self.assertEqual(g["asking_total_rub"]["p50"], 200)
        self.assertEqual(g["delivered_total_rub"]["n"], 4)
        self.assertIsNone(g["delivered_total_rub"]["p50"])
        self.assertEqual(r["coverage_recent"]["3090-24"]["partial"], 1)

    def test_empty_and_no_lookahead(self):
        self.assertEqual(stats.build_report([], self.p, self.now)["cohorts"], [])
        a = self.cycle(8, 13, [(i, {}) for i in range(1, 6)])
        b = self.cycle(15, 10, [(i, {}) for i in range(1, 6)])
        r = stats.build_report([a, b], self.p, self.now)
        self.assertEqual(r["historical_cutoffs"]["7"]["cycles_total"], 0)
        self.assertIsNone(r["cohorts"][0]["historical_comparisons"]["7"]["previous_asking_total_rub"]["p50"])

    def test_conflicting_archive_rejected(self):
        a = self.cycle(15, 10, [])
        b = self.cycle(15, 10, [], status="error")
        with self.assertRaises(ValueError):
            stats.build_report([a, b], self.p, self.now)
