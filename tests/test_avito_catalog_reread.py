from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_catalog_reread import reason


class RereadTests(unittest.TestCase):
    def check(self, **changes):
        row = dict(status="в выдаче", pending=False, offer_type={"source":"detail"},
                   detail_at="2026-12-18T15:00:00+03:00", last_seen="2026-12-19T12:00:00Z")
        row.update(changes)
        return reason(row, datetime(2026,12,19,12,tzinfo=timezone.utc))

    def test_archive(self):
        for status in ("недоступно","устарело","пропуск"):
            self.assertIsNone(self.check(status=status,pending=True))

    def test_missing_or_pending(self):
        for changes in (dict(pending=True),dict(detail_at=None),dict(offer_type={"source":"search"})):
            self.assertTrue(self.check(**changes))

    def test_boundary(self):
        self.assertIsNone(self.check())
        self.assertIn("24",self.check(detail_at="2026-12-18T11:59:59Z"))
        self.assertIsNone(self.check(price_changed_at="2026-12-18T12:00:00Z"))
        self.assertIn("Цена",self.check(price_changed_at="2026-12-18T12:00:01Z"))

    def test_bad_dates(self):
        for key in ("detail_at","last_seen","price_changed_at"):
            for value in ("bad","2026-12-19T10:00:00","2026-12-20T12:00:00Z",1):
                self.assertTrue(self.check(**{key:value}))
