"""Regression checks for strict operation and shipping evidence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_facets import inspect_offer


class StrictEvidence(unittest.TestCase):
    def test_operation(self):
        for claim in ("Работает отлично без сбоев", "Все тесты уверенно проходит",
                      "Работоспособность проверена тестами LinX"):
            self.assertEqual(inspect_offer("CPU",claim)["condition"],"working")
            for issue in ("Под востановление","На восстановление","Тесты с ошибками","Не включается"):
                self.assertNotEqual(inspect_offer("CPU",claim+". "+issue)["condition"],"working")

    def test_false_operation(self):
        for claim in ("Кулер работает отлично без сбоев","Не все тесты уверенно проходит",
                      "Работает отлично без сбоев?", "Любые тесты на месте"):
            self.assertNotEqual(inspect_offer("CPU",claim)["condition"],"working")

    def test_restricted_shipping(self):
        for clause in ("Почтой России не отправляю.", "Без согласования я не отправляю!",
                       "Доставкой по городу не занимаюсь.", "Доставка только по договоренности"):
            flags=inspect_offer("Процессор",clause+" Авито доставкой отправлю.")
            self.assertFalse(flags["delivery_refused"])
            self.assertTrue(flags["delivery_restricted"])
            self.assertTrue(inspect_offer("Процессор",clause+" Только самовывоз.")["delivery_refused"])

    def test_multiple_cpus(self):
        facts=inspect_offer("Xeon E5-2695v3","В наличии 4 одинаковых CPU. Работоспособность проверена тестами.")
        self.assertEqual(facts["quantity"],4)
