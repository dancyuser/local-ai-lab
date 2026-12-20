import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_catalog_promising import classify


def row(**changes):
    item = dict(title="GeForce RTX 3060 12GB", category="gpu", target="3060-12",
                matched=True, pending=False, detail_at="2026-12-19T00:00:00+00:00",
                status="в выдаче", url="https://www.avito.ru/test", last_price=38000,
                offer_type=dict(kind="product", source="detail"),
                offer_facts=dict(composition="product", condition="unknown"))
    return dict(item, **changes)


class Promising(unittest.TestCase):
    def test_condition_only(self):
        item = row()
        self.assertIn("работоспособность", classify(item,"condition_unconfirmed"))
        self.assertEqual(item["offer_facts"]["condition"], "unknown")
        item["offer_facts"]["condition_claim"]="positive_description"
        self.assertIn("положительно",classify(item,"condition_unconfirmed"))
        for reason in ("candidate","unmatched","stale_detail","inactive"):
            self.assertIsNone(classify(item,reason))

    def test_other_exclusions(self):
        for changes in (dict(title="RTX 3060 Ti 12GB"),dict(title="RTX 3060 12GB в корпусе 3090"),
                        dict(title="GTX 1070 8GB"),dict(price_hints=[18000,38000]),
                        dict(matched=False),dict(risk_hint=True),dict(kit_hint=True),
                        dict(pending=True),dict(attribute_conflict="gpu_memory"),
                        dict(offer_type=dict(kind="multi",source="detail"))):
            with self.subTest(changes=changes):
                self.assertIsNone(classify(row(**changes),"condition_unconfirmed"))
        for change in (dict(condition="unchecked"),dict(condition="broken"),dict(quantity=2),
                       dict(composition="box"),dict(defect="не работает")):
            item=row()
            item["offer_facts"].update(change)
            self.assertIsNone(classify(item,"condition_unconfirmed"))
