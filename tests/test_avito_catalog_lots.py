import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_catalog_lots import classify


def lot(title, body="", attributes=""):
    return classify(dict(title=title,last_price=8000),body,attributes)


class Lots(unittest.TestCase):
    def test_mixed(self):
        row=lot("Комплект X99 + Xeon E5 2670v3 + DDR4 16ГБ","Цена за комплект")
        self.assertEqual(row["components"],["Плата","Процессор","Память"])
        self.assertEqual(row["lot_price"],8000)
        self.assertTrue(row["review_only"])
        self.assertIsNone(row["quantity"])

    def test_detail_only(self):
        row=lot("Материнская плата X99","В комплекте с процессором E5-2680v4. Без оперативной памяти.")
        self.assertEqual(row["components"],["Плата","Процессор"])
        self.assertIsNone(row["lot_price"])

    def test_memory(self):
        row=lot("DDR4 4x16GB", "Комплект памяти для плат X99 и процессоров Xeon, цена за весь комплект")
        self.assertEqual(row["components"],["Память"])
        self.assertEqual(row["quantity"],4)
        self.assertEqual(row["lot_price"],8000)
        row=lot("DDR4 4x16GB","Продаю комплект, цена за модуль")
        self.assertIsNone(row["lot_price"])
        self.assertEqual(row["price_basis"],"unit")

    def test_conflict(self):
        row=lot("DDR4 2x16GB","Цена за комплект", "Количество модулей в комплекте: 4")
        self.assertIsNone(row["lot_price"])
        self.assertIsNone(row["quantity"])
        self.assertTrue(row["warnings"])

    def test_non_lots(self):
        for title,body in [
            ("RTX 3060 12GB","В комплекте коробка и документы"),
            ("Модуль DDR4 ECC 16GB","Для плат X99 и Xeon, в наличии 12 шт. Цена за штуку"),
            ("Плата X99","Поддерживает Xeon и память DDR4"),
            ("Плата X99","Могу отдать с процессором за доплату"),
            ("Набор кабелей","Для процессора и платы"),
            ("Куплю комплект X99 + Xeon",""),
            ("Комплект X99 + Xeon","Под восстановление")]:
            with self.subTest(title=title,body=body):
                self.assertIsNone(lot(title,body))

    def test_optional_price_and_component(self):
        choice=lot("Процессор Xeon E5 1650V4","Можно вместе с материнской платой X99. Цена за комплект 9980руб.")
        self.assertIsNone(choice["lot_price"])
        self.assertEqual(choice["quoted_totals"],[9980])
        kit=lot("Комплект X99","Плата + процессор. Отдельно могу продать память 32 ГБ.")
        self.assertNotIn("Память",kit["components"])

    def test_reverse_count_and_mixed_kit(self):
        self.assertEqual(lot("Память 64GB (32GBx2) DDR4")["quantity"],2)
        self.assertEqual(lot("Intel i7 7700K комплект Strix Maximus")["components"],["Плата","Процессор"])
