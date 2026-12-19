import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_facets import inspect_offer, label


class DescriptionTests(unittest.TestCase):
    def test_claims(self):
        for text in ["Видеокарта в отличном состоянии! Работает на отлично.",
                     "Проблем и нареканий нет. В комплекте родная коробка.",
                     "Проверена, работает", "Исправно работает", "Работает без нареканий"]:
            with self.subTest(text=text):
                facts=inspect_offer("Видеокарта RTX 3060 12GB",text)
                self.assertEqual(facts["condition"],"working")
                self.assertTrue(facts["condition_evidence"])
                self.assertEqual(facts["composition"],"product")

    def test_cosmetic(self):
        facts=inspect_offer("Видеокарта RTX 3060","В отличном состоянии. Коробка не сохранилась.")
        self.assertEqual(facts["condition"],"unknown")
        self.assertEqual(facts["condition_claim"],"positive_description")

    def test_uncertainty(self):
        for text in ["Работает на отлично. Нет изо", "Вентилятор работает стабильно",
                     "Видеокарта рабочая только иногда", "Была полностью исправна",
                     "Работает на отлично? Не проверял.", "Условно рабочая. Работает стабильно.",
                     "Полностью рабочая. "+"Описание. "*800+"Не включается.",
                     "Полностью рабочая. Иногда зависает.",
                     "Полностью рабочая. Проверить нет возможности."]:
            with self.subTest(text=text):
                self.assertNotEqual(inspect_offer("RTX 3090",text)["condition"],"working")

    def test_box_and_lot_are_distinct(self):
        self.assertEqual(label(inspect_offer("Коробка от RTX 3090","Карта исправна.")),"box")
        self.assertEqual(label(inspect_offer("Материнская плата X99 с Xeon E5-2630","Работает стабильно.")),"bundle")

    def test_delivery_against_badge(self):
        for text in ["Доставкой на данный момент времени отправить не могу.",
                     "Только самовывоз", "Без доставки", "Авито доставкой не пользуюсь"]:
            self.assertTrue(inspect_offer("RTX 3090",text)["delivery_refused"])
        self.assertFalse(inspect_offer("RTX 3090","Доставкой отправлю")["delivery_refused"])
