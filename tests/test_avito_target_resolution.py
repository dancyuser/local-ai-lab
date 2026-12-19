import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_target_resolution import resolve


class ResolutionTest(unittest.TestCase):
    def setUp(self):
        self.row = dict(title="Intel Xeon E5-2640 v3", category="cpu",
                        matched=False, target="other", query="i7-x99")

    def test_exact_title_replaces_route_not_query(self):
        result = resolve(self.row)
        self.assertEqual(result["target"], "e5-2640v3")
        self.assertTrue(result["matched"])
        self.assertEqual(result["original_target"], self.row["target"])
        self.assertFalse(result["original_matched"])
        self.assertEqual(result["query"], "i7-x99")
        self.assertEqual(resolve(result), result)
        self.assertFalse(self.row["matched"])

    def test_refine_family(self):
        result = resolve(dict(self.row, title="Xeon E5-2678v3", matched=True, target="xeon-other"))
        self.assertEqual(result["target"], "e5-2678v3")
        self.assertEqual(result["original_target"], "xeon-other")

    def test_preserve_original_title_and_pending(self):
        result = resolve(dict(self.row, category="other", title="RTX 3060",
                              model_title="RTX 3060 12 GB", pending=True))
        self.assertEqual(result["target"], "3060-12")
        self.assertEqual(result["category"], "gpu")
        self.assertEqual(result["title"], "RTX 3060")
        self.assertTrue(result["pending"])

    def test_block_ambiguous_and_wrong_subject(self):
        for override in (dict(kit_hint=True),dict(category="bundle"),dict(category="board"),
                         dict(category="accessory"),dict(category="system"),dict(risk_hint=True),
                         dict(offer_facts=dict(contains_bundle=True)),
                         dict(title="E5-2640v3 + E5-2650v4"),dict(title="Xeon E5"),
                         dict(title="Куплю Xeon E5-2640v3")):
            with self.subTest(override=override):
                row=dict(self.row,**override)
                self.assertEqual(resolve(row),row)
