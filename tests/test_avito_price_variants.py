"""Synthetic exact-model and conflicting-attribute tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_price_audit import compare, exact_targets


class VariantTests(unittest.TestCase):
    def test_family_is_not_a_price_group(self):
        for title, key in [
                ("Intel Xeon E5‑2678 V3", "e5-2678v3"),
                ("Процессор Xeon 2698в4", "e5-2698v4"),
                ("Е5 1620v4", "e5-1620v4"),
                ("EPYC 7302P", "7302p"),
                ("Intel i7 5930K", "i7-5930k"),
                ("MSI Ventus 3X RTX 3090 24GB", "3090-24"),
                ("RTX 3060 Ventus 2X 12GB", "3060-12"),
                ("Tesla V100 PCI-E 32GB", "v100-pcie-32"),
                ("DDR4 ECC Reg 16GB 2400MHz", "rdimm-16-2400"),
                ("DDR4 eсc Rеg 16Гб 2666МГц", "rdimm-16-2666"),
                ("16Gb DDR4-2933 RDIMM ECC", "rdimm-16-2933")]:
            with self.subTest(title=title):
                self.assertEqual(exact_targets(title), {key})

    def test_ambiguous_or_wrong(self):
        for title in ["Xeon E5 2640", "Xeon E5 2640v3/v4", "Xeon E5 2640v3 2650v3",
                      "Xeon 2698v4 ES", "Xeon 2698v4 x2 + кулер", "EPYC 7302 P",
                      "DDR4 ECC Reg 16GB 2400 2666", "DDR4 ECC Reg 16GB 2666 16x2",
                      "V100 SXM2 PCIe 16GB", "3x RTX 3090 24GB", "RTX 3090",
                      "RTX 3090 24GB Ti", "2x MSI Ventus 3X RTX 3090 24GB",
                      "RTX 3090 20 GB", "RTX 3090 24GB / 3060", "RTX 3090 24GB 10шт"]:
            with self.subTest(title=title):
                self.assertFalse(exact_targets(title))

    def test_verified_capacity_and_conflicting_attributes(self):
        now = "2026-12-19T06:00:00+00:00"
        row = dict(id="a", region="rf", target="3090-24", matched=True, title="RTX 3090",
                   model_title="RTX 3090 24GB", status="в выдаче", pending=False,
                   detail_at=now, last_price=110000, url="https://avito.ru/test",
                   offer_type=dict(source="detail", kind="product"),
                   offer_facts=dict(composition="product", condition="working"))
        report = compare([row, dict(row, id="b", attribute_conflict=True)], now)
        group = report["groups"][0]
        self.assertEqual(group["counts"], {"candidate": 1, "attribute_conflict": 1})
        self.assertEqual(group["sources"][0]["title"], row["title"])

    def test_delivery_rejection_before_routing(self):
        row = dict(region="rf", target="other", matched=False, offer_facts=dict(delivery_refused=True))
        data = compare([row, dict(row, region="spb")], "2026-12-19T06:00:00+00:00")
        rf, local = data["groups"]
        self.assertEqual(rf["counts"], {"delivery_refused": 1})
        self.assertTrue(rf["sources"][0]["delivery_refused"])
        self.assertEqual(local["counts"], {"unmatched": 1})
