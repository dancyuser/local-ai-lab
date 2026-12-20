"""Synthetic component, pricing and option regressions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_catalog_lots import classify


def kit(body,title="Комплект X99-QD4 + Xeon E5 2670 v3 + DDR4 2x8GB"):
    return classify(dict(title=title,last_price=8000),body,"")


class Components(unittest.TestCase):
    def test_capacity_choices_are_separate(self):
        data=kit("Вариант 1: с DDR4 2х8 ГБ — 8 000 ₽\nС 32 ГБ ОЗУ - 11к")
        self.assertEqual([(v["memory_gb"],v["modules"],v["price"]) for v in data["variants"]],
                         [(16,2,8000),(32,None,11000)])
        self.assertIsNone(data["lot_price"])
        self.assertFalse(kit("Раньше с 32 ГБ - 11к")["variants"])

    def test_single_total_and_conflicting_evidence(self):
        for text in ("Всё вместе — 8 000 ₽","Стоимость комплекта: 8к"):
            self.assertEqual(kit(text)["lot_price"],8000)
        for text in ("Цена за комплект 8000 ₽\nС 32 ГБ - 11к",
                     "Цена за комплект 8000 ₽\nТолько при покупке на 9000 ₽",
                     "Не за комплект", "Весь комплект — 9000 ₽",
                     "Цена за комплект. DDR4 4x8GB"):
            self.assertIsNone(kit(text)["lot_price"],text)

    def test_suffixed_models(self):
        for cpu,model in [("2697AV4","2697A v4"),("2630L v3","2630L v3"),("2680-v3","2680 v3")]:
            data=kit("Рабочий комплект",f"Комплект X99-AR9 + Xeon E5 {cpu} + DDR4 2x8GB")
            models={p["model"] for p in data["parts"]}
            self.assertIn("E5-"+model,models)
            self.assertIn("X99-AR9",models)

    def test_distinct_kit_and_module_prices(self):
        data=kit("Комплект из 4 модулей. Цена за 1 модуль.\nКомплект отдам за 29К.", "Память DDR4 4x16GB")
        self.assertEqual(data["price_basis"],"unit")
        self.assertEqual(data["quoted_totals"],[29000])
        self.assertIsNone(data["lot_price"])
        data=kit("4 модуля LRDIMM. Каждый модуль имеет объём 32ГБ. Цена за весь комплект.", "Комплект DDR4")
        self.assertEqual(data["parts"][0]["model"],"DDR4 LRDIMM 32 ГБ за модуль")

    def test_explicit_memory(self):
        data=kit("Продаю материнскую плату X99 с 12-ядерным процессором Intel Xeon E5 2680 v3. "
                 "Ко всему этому идёт 16 гигабайт оперативной памяти.", "X99 + Xeon E5 2680 v3")
        self.assertEqual(data["parts"][-1]["model"],"16 ГБ в комплекте")
        self.assertEqual(data["lot_price"],8000)
        data=kit("Комплект из 4 модулей. Объём одного модуля 64 ГБ. Суммарный объём комплекта 256 ГБ. "
                 "2 модуля Hynix. 2 модуля Micron. Цена за 1 модуль.", "DDR4 ECC 64 ГБ")
        self.assertEqual(data["quantity"],4)
        self.assertIsNone(data["lot_price"])

    def test_scope(self):
        for line in ("Продажа комплектом", "Комплект продается целиком", "Продаю всё комплектом!"):
            self.assertEqual(kit(line)["lot_price"],8000)
        for line in ("В приоритете продажа комплектом", "Не продаю комплектом", "Продаю комплектом или по частям"):
            self.assertIsNone(kit(line)["lot_price"])
        data=kit("Продам комплект из материнской платы и процессора")
        self.assertEqual(data["price_basis"],"likely")
        self.assertIsNone(data["lot_price"])
        self.assertEqual(kit("Стоимость указана за 1шт.")["price_basis"],"unit")
        self.assertIsNone(kit("Продажа комплектом\nЦена:2990₽\nПродам комплект")["lot_price"])

    def test_addons(self):
        data=kit("Добавить оперативной памяти DDR4 16GB + 4500\nКулер 6 медных трубок + 1500\nCPU 6 ядер + 1200")
        self.assertEqual([v["price"] for v in data["variants"]],[4500,1500])
        self.assertTrue(all(v["conditional"] for v in data["variants"]))

    def test_silent_kits(self):
        self.assertIn("СЖО",kit("","Intel core i7 6900k + СЖО")["components"])
        self.assertEqual(kit("","Память DDR4 16GB(2x8)")["quantity"],2)
        self.assertIsNone(kit("","Память DDR4 32GB(2x8)"))
        self.assertIsNone(kit("","Память DDR4 16GB(16x1)"))
        self.assertIn("Память",kit("Плата X99, поддержка M2. Процессор Inтеl E5 2698bv3. Оперативная память 32GB DDR3","X99xd3, 2698bv3 DDR3")["components"])
        self.assertIsNone(kit("Поддерживает два процессора Xeon","X99 dual"))
        self.assertEqual(kit("Два процессора Xeon E5 2680 v4 и две башни","X99 dual")["parts"][1]["quantity"],2)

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

    def test_bundle_includes_processor(self):
        title="Материнская плата X99 с процессором"
        text="Материнская плата X99 в комплекте с процессором Xeon E5-2660 v4."
        self.assertEqual(kit(text,title)["lot_price"],8000)
        for qualifier in ("В наличии 2 штуки", "Покупал раньше", "По желанию", "Доплата 500р", "Цена от 1000р"):
            self.assertIsNone(kit(text+" "+qualifier,title)["lot_price"])
        data=kit("Памяти нет только процессор и плата",title)
        self.assertNotIn("Память",data["components"])

    def test_compatibility_not_bundle(self):
        self.assertIsNone(kit("Плата для работы с процессорами сокета LGA1150","Материнская плата X10"))
        self.assertIsNone(kit("В наличии так же мат. платы и процессоры","AMD EPYC 7543"))
        self.assertIsNone(kit("Процессоры, оперативная память и видеокарты в комплект не входят.","Материнская плата X99"))

    def test_price_issue(self):
        for text,code in [
            ("Цена за комплект 8000 рублей","resolved"),
            ("Цена за комплект 9000 рублей","conflict"),
            ("Продам рабочий комплект","likely"),
            ("Предоплата","prepay"),
            ("Могу продать по отдельности","separate"),
            ("Цену предлагайте","negotiable"),
            ("Цена с доставкой","delivery"),
            ("Могу добавить кулер","options"),
            ("","unspecified")]:
            with self.subTest(text=text):
                data=kit(text)
                self.assertEqual(data["price_issue"],code)
                self.assertTrue(data["price_action"])
                self.assertEqual(bool(data["lot_price"]),code=="resolved")
        data=kit("Продам по отдельности.\nПроцессор — 7 500 ₽\nСЖО — 1500 ₽")
        self.assertEqual([v["price"] for v in data["variants"]],[7500,1500])
        self.assertIsNone(data["lot_price"])

    def test_extra_price_lists(self):
        data=kit("Цена 7тысяч торг (≈7600 цена с доставкой)")
        self.assertEqual([v["price"] for v in data["variants"]],[7000,7600])
        self.assertEqual(data["price_issue"],"delivery")
        data=kit("Комплект из процессора и платы.\n1) X99 - 5000 💰\n2) Ryzen - 4500 💰")
        self.assertEqual([v["price"] for v in data["variants"]],[5000,4500])
        self.assertEqual(data["price_issue"],"separate")
        self.assertIsNone(data["lot_price"])
