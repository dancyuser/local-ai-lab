import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_catalog_multi import classify


class Multiple(unittest.TestCase):
    def check(self,body,**kw):
        return classify(dict(title="Процессоры",**kw),body,"")

    def test_prices(self):
        data=self.check("E5-2650 v3 — 2 100 ₽ за шт.\nE5-2680 v4: 4300 руб\nДоставка CPU 400 ₽")
        self.assertEqual([i["price"] for i in data["items"]],[2100,4300])
        self.assertEqual(data["items"][0]["basis"],"за штуку")
        self.assertTrue(data["review_only"])

    def test_ambiguous(self):
        for text in ["DDR4 PC4-2133P\nDDR4 PC4-2400P","X99 - 1000 руб\nXeon E5-2650 дешевле 1500 руб",
                     "RTX 3060 от 20000 ₽\nRTX 3090 80000/90000 ₽",
                     "E5-2650 — 2000 ₽\nE5-2650 — 2300 ₽\nE5-2680 — 3400 ₽",
                     "X99 - 1000 руб\nдоставка платы X99 - 800 руб"]:
            self.assertIsNone(self.check(text))

    def test_lots(self):
        text="Xeon E5-2650 - 1200 ₽\nПлата X99 - 3900 ₽"
        self.assertIsNone(self.check(text,kit_hint=True))
        self.assertIsNone(self.check("Продаю только комплектом\n"+text))
        self.assertIsNotNone(self.check("Можно отдельно\n"+text,kit_hint=True))
        self.assertIsNone(self.check(text,pending=True))

    def test_hpe_suffixes(self):
        self.assertIsNone(self.check("DDR4 128GB HPE P03055-091 Р00928-В21\nHPE P06191-001 P11040-B21"))
