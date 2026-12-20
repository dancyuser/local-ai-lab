import json
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import avito_hourly as hourly
import avito_stream as stream
from avito_flow import LABELS
from avito_quality import assess


class Routes(unittest.TestCase):
    def test_expansion(self):
        cfg = json.loads((ROOT/"marketplace/watch/avito.example.json").read_text(encoding="utf8"))
        groups = [g for g in cfg["groups"] if g["enabled"]]
        self.assertEqual(len(groups), len({g["id"] for g in groups}))
        urls = set()
        for g in groups:
            self.assertIn(g["category"], LABELS)
            for rf in (False, True):
                url = hourly.search(cfg, stream.query(g, rf))
                urls.add(url)
                args = parse_qs(urlsplit(url).query)
                self.assertTrue(args["f"])
                self.assertEqual(args.get("d"), ["1"] if rf else None)
                self.assertEqual(args["pmax"], ["150000"])
        self.assertEqual(len(urls), len(groups)*2)
        self.assertGreaterEqual(len(groups), 59)
        by_id = {g["id"]: g for g in groups}
        for key in ("psu-850", "case", "cooler-sp3", "a5000", "4060ti-16", "sn850x-2tb"):
            g = by_id[key]
            self.assertRegex(g["query"], re.compile(g["title_pattern"], re.I))
        self.assertNotRegex("SSD SN850X 12TB", re.compile(by_id["sn850x-2tb"]["title_pattern"], re.I))
        self.assertFalse(assess(dict(target="psu-850", category="psu", title="БП 850Вт",
                                    description="БП 850Вт", price=5000, detail_at="now"))["offers"])
