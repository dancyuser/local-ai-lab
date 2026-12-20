"""Synthetic regressions for inventory, terms and memory configuration."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avito_catalog_lots import classify


def kit(body, title="X99 + 1650V4 + 32GB DDR4"):
    return classify(dict(title=title, last_price=12000), body, "")


class KitReview(unittest.TestCase):
    def test_xeon_with_inventory(self):
        lot = kit("Мaтеринскaя плата + 1650V4. Есть в наличии процессоры, кулеры.",
                  "Кoмплeкт X99 + 1650V4")
        self.assertEqual(lot["components"], ["Плата", "Процессор"])
        self.assertEqual(lot["parts"][1]["model"], "E5-1650 v4")

    def test_quantity_and_scope(self):
        for body in ("Комплект из трех модулей. Три планки по 8 ГБ.",
                     "В наличии три штуки. Объем каждой плашки по 8гб. Цена за все три плашки."):
            lot = kit(body, "DDR4 24GB")
            self.assertEqual(lot["parts"][0]["quantity"], 3)
            self.assertIn("8 ГБ за модуль", lot["parts"][0]["model"])
        lot = kit("DDR4 2x8 2133 MHz RDIMM. Продам комплектом",
                  "Материнская плата с процессором E5-2640 v4")
        self.assertEqual(lot["parts"][-1], dict(name="Память", model="DDR4 RDIMM 8 ГБ за модуль", quantity=2))

    def test_exclusion(self):
        lot = kit("Плата с поддержкой памяти. Цена за набор без памяти.")
        self.assertNotIn("Память", lot["components"])
        self.assertIsNone(lot["lot_price"])
        self.assertIsNone(kit("Комплект. Слоты памяти не работают."))
        lot = kit("Процессор и материнская плата. Максимальная частота памяти 3200 МГц.",
                  "Комплект i5-12400 / H610 DDR4")
        self.assertEqual(lot["components"], ["Плата", "Процессор"])
        lot = kit("В комплекте крепления для кулера, без самого кулера.")
        self.assertNotIn("Кулер",lot["components"])
        self.assertIsNone(kit("Плата X99 или комплект с CPU и памятью", "Плата X99"))

    def test_paired_unit(self):
        lot = kit("Две планки по 32ГБ. Цена за каждую планку. Продаются парой.", "DDR4 32GB")
        self.assertEqual(lot["price_basis"], "unit")
        self.assertIsNone(lot["lot_price"])
        self.assertEqual(lot["quantity"],2)
        lot = kit("Комплект. Характеристики: Тип памяти DDR4 RDIMM. Не смешивайте с LRDIMM.",
                  "DDR4 2x8GB")
        self.assertEqual(lot["parts"][0]["model"], "DDR4 RDIMM 8 ГБ за модуль")

    def test_terms(self):
        lot = kit("Самовывоз — 12 000 ₽\nС доставкой — 13к")
        self.assertEqual(lot["price_issue"], "delivery")
        self.assertEqual([v["price"] for v in lot["variants"]], [12000, 13000])
        self.assertIsNone(lot["lot_price"])
        for qualifier in ["При самовывозе", "+10% при оплате", "Можете изменить комплект"]:
            self.assertIsNone(kit("Цена за комплект. " + qualifier)["lot_price"])
        self.assertEqual(kit("Итого за комплект: 12 000")["lot_price"], 12000)
        self.assertIsNone(kit("Итого за комплект: 16 000")["lot_price"])
        self.assertIsNone(kit("Итого за комплект: 16 000 МГц")["lot_price"])

    def test_desktop_kits(self):
        for title,body,expected in (
            ("Комплект Ryzen 5 5600/5600x + A520M","Плата на выбор. Могу добавить память.",
             {"Плата","Процессор"}),
            ("Комплект i5-14600KF + B760M","Комплект i5‑14600KF + B760M + СЖО. Память: DDR5‑5600 штатно.",
             {"Плата","Процессор","СЖО"}),
            ("H410M + процессор + охлаждение + БП","Материнская плата с процессором i5-10400F и кулером.",
             {"Плата","Процессор","БП","Кулер"}),
            ("Комплект майнинг фермы","Комплект. Блок питания 1кВт, память 4 ГБ, SSD на 16ГБ, процессор.",
             {"БП","Память","SSD","Процессор"})):
            with self.subTest(title=title):
                self.assertEqual(set(kit(body,title)["components"]),expected)
