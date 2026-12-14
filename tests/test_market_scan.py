import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import market_watch as mw
import market_scan as ms


class ScanTest(unittest.TestCase):
    p = mw.policy()
    now = datetime(2026, 12, 16, tzinfo=timezone.utc)

    def row(self, at, price=10000, **kw):
        return {"url": "https://www.avito.ru/test/fake_gpu_9000000001",
                "observed_at": at, "target": "3090-24", "sku_key": "rtx3090-24gb",
                "region": "spb", "condition": "used", "identity": "exact",
                "availability": "listed", "price_rub": price, "price_basis": "unit",
                "quantity": 1, "delivery_rub": None, "extras_rub": None,
                "flags": [], **kw}

    def cycle(self, hour, rows=None, status="complete", day=14):
        rows = [] if rows is None else rows
        return {"schema": 1, "started_at": f"2026-12-{day}T{hour:02}:00:00Z",
                "finished_at": f"2026-12-{day}T{hour:02}:05:00Z",
                "coverage": [{"target": t["id"],
                              "status": status if t["id"] == "3090-24" else "not_run",
                              "normalized_rows": sum(r["target"] == t["id"] for r in rows)}
                             for t in self.p["targets"]], "observations": rows}

    def test_unchanged_refresh_and_omission(self):
        a = self.cycle(10, [self.row("2026-12-14T10:02:00Z")])
        b = self.cycle(11, [self.row("2026-12-14T11:02:00Z")])
        c = self.cycle(12, status="captcha")
        result = ms.replay([c, b, a, b], self.p, self.now)
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(len(result["audit"]), 3)
        self.assertEqual(result["audit"][1]["unchanged"], 1)
        self.assertEqual(result["last_seen"]["9000000001"].hour, 11)
        self.assertEqual(result["latest"]["9000000001"]["availability"], "listed")

    def test_price_change_and_idempotent_order(self):
        a = self.cycle(10, [self.row("2026-12-14T10:02:00Z")])
        b = self.cycle(11, [self.row("2026-12-14T11:02:00Z", 8000)])
        reordered = {**a, "coverage": list(reversed(a["coverage"]))}
        result = ms.replay([a, reordered, b], self.p, self.now)
        self.assertEqual(len(result["events"]), 2)
        self.assertEqual(result["audit"][1]["changed"], 1)

    def test_conflicting_cycle(self):
        a = self.cycle(10)
        b = self.cycle(10, status="error")
        with self.assertRaises(ValueError):
            ms.replay([a, b], self.p, self.now)

    def test_strict_coverage_and_privacy(self):
        good = self.cycle(10)
        bad_count = {**good, "observations": [self.row("2026-12-14T10:02:00Z")]}
        for bad in ({**good, "coverage": good["coverage"][:-1]},
                    {**good, "seller_id": "not allowed"}, bad_count,
                    self.cycle(10, [self.row("2026-12-14T10:02:00Z", seller_id="x")]),
                    self.cycle(10, [self.row("2026-12-14T11:02:00Z")])):
            with self.assertRaises(ValueError):
                ms.validate_cycle(bad, self.p, self.now)

    def test_daily_report(self):
        a = self.cycle(10, [self.row("2026-12-14T10:02:00Z")])
        b = self.cycle(11, [self.row("2026-12-14T11:02:00Z")])
        c = self.cycle(12, status="captcha")
        d = self.cycle(10, [self.row("2026-12-15T10:02:00Z", 9000)], day=15)
        report = ms.daily_report([a, b, c, d], self.p, date(2026, 12, 14), self.now)
        self.assertEqual(report["cycle_count"], 3)
        self.assertEqual(report["event_counts"], {"new": 1, "changed": 0, "unchanged": 1})
        self.assertEqual(report["targets"]["3090-24"]["status_counts"]["captcha"], 1)
        self.assertEqual(report["targets"]["3090-24"]["fresh_listed_at_end"], 1)
        self.assertNotIn(b"9000000001", ms.packed(report))
        self.assertNotIn(b"avito.ru", ms.packed(report))
        with self.assertRaises(ValueError):
            ms.daily_report([], self.p, date(2026, 12, 16), self.now)

    def test_zero_scan_not_zero_market(self):
        report = ms.daily_report([], self.p, date(2026, 12, 14), self.now)
        self.assertEqual(report["cycle_count"], 0)
        self.assertFalse(report["purchase_ready"])

    def test_write_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            ms.write_once(path, {"a": 1})
            ms.write_once(path, {"a": 1})
            with self.assertRaises(ValueError):
                ms.write_once(path, {"a": 2})
