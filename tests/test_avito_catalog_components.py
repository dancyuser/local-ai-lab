"""Synthetic component, pricing and option regressions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_catalog_lots import classify


def kit(body,title="Комплект X99-QD4 + Xeon E5 2670 v3 + DDR4 2x8GB"):
    return classify(dict(title=title,last_price=8000),body,"")


class Components(unittest.TestCase):
    def test_models(self):
        data=kit("Цена за комплект 8000 рублей")
        self.assertEqual(data["lot_price"],8000)
        self.assertEqual([p["model"] for p in data["parts"]],["X99-QD4","E5-2670 v3","DDR4 8 ГБ за модуль"])
        self.assertEqual(data["parts"][-1]["quantity"],2)
        self.assertIsNone(kit("Процессор E5 2680 v4")["parts"][1]["model"])

    def test_options(self):
        data=kit("Состав за цену 11000р на DDR3:\nСостав за цену 16 000 ₽ на DDR4:")
        self.assertEqual([(v["name"],v["price"]) for v in data["variants"]],[("Состав DDR3",11000),("Состав DDR4",16000)])
        self.assertTrue(all(v["conditional"] for v in data["variants"]))
        self.assertIsNone(data["lot_price"])
        self.assertEqual(kit("Цена 9к за весь комплект")["quoted_totals"],[9000])

    def test_split(self):
        data=kit("Цена за все 8000 рублей.\nПо отдельности только парами, цена пары 4500 рублей.","Память DDR4 4x16GB")
        self.assertEqual([v["price"] for v in data["variants"]],[8000,4500])
        self.assertIsNone(data["lot_price"])

    def test_extras(self):
        data=kit("Цена без кулера - 8000 рублей. Кулер новый если нужен плюс 800 рублей.")
        self.assertNotIn("Кулер",data["components"])
        self.assertEqual(data["variants"][-1]["price"],800)
        self.assertIsNone(data["lot_price"])
        self.assertFalse(kit("Плата 5000 рублей, процессор 3000 рублей (самовывоз)")["variants"])

    def test_cpu_spec(self):
        self.assertIsNone(kit("Контроллер памяти, 4 канала с памятью DDR4","Intel Xeon E5-1660 v3"))

    def test_only_lot(self):
        for claim in ("Продаю только комплектом", "Строго одним лотом", "Цена за материнскую плату и процессор"):
            self.assertEqual(kit(claim,"Комплект X99 + Xeon E5-2680 v4")["lot_price"],8000)
        data=kit("Цена 12900 рублей действительна при условии оплаты через терминал.\nЦена при условии оплаты наличными – 11900 рублей")
        self.assertEqual([v["price"] for v in data["variants"]],[12900,11900])
        self.assertTrue(all(v["conditional"] for v in data["variants"]))
        self.assertIsNone(data["lot_price"])
