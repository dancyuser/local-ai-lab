import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_offer_types as offers
from avito_train_offers import split


class OfferTypes(unittest.TestCase):
    def test_disclosures_and_complete_lists(self):
        for body,expected in [
            ("Работоспособность под вопросом","unclear"),
            ("Не работают два слота","broken"),
            ("В комплекте отдам процессор","bundle"),
            ("Сборка на Xeon 2673 v3 с 4 каналом DDR3","bundle"),
            ("Возврат в случае неисправности","product"),
            ("Нет изображения, в ремонт или на запчасти","broken")]:
            self.assertEqual(offers.classify("Материнская плата",body)["kind"],expected)
        lot=offers.classify("Видеокарты","RTX 3060 26000 ₽\nRTX 3090 не работает 42000 ₽")
        self.assertEqual(lot["kind"],"multi")
        self.assertIn("broken",lot["flags"])

    def test_tail_disclosures_and_prices(self):
        for disclosure,kind in [
                ("Без графического чипа","parts"),("GPU выпаян","parts"),("нет чипа","parts"),
                ("Под доноры","parts"),("Перестала работать","broken"),
                ("Только коробка от видеокарты","box"),
                ("Цена условная","unclear"),("Всё работает, кроме слота памяти","unclear"),
                ("RTX 3060 за 24000 ₽ или 22000 ₽","multi")]:
            body="Полностью исправна. "+"Комплектация. "*650+"\n"+disclosure
            with self.subTest(disclosure=disclosure):
                self.assertEqual(offers.classify("RTX 3090",body)["kind"],kind)
        for body in ("Не сломана, не на запчасти","Не донор, не сломана",
                     "Без неисправностей","Нет чипсета на плате"):
            self.assertEqual(offers.classify("RTX 3090",body)["kind"],"product")

    def test_classes(self):
        # Constructed tests only. These never enter the archive or training data.
        examples={
            "box":("Коробка от RTX 3060","Только пустая упаковка"),
            "product":("Видеокарта RTX 3060","Продам видеокарту с коробкой. Не ремонтировалась"),
            "service":("Ремонт видеокарт и ноутбуков","Диагностика за 500 руб."),
            "wanted":("Куплю Xeon 2673 v4","Нужен работающий процессор"),
            "broken":("RTX 3060 под ремонт","Работает нестабильно"),
            "parts":("Плата x99 на запчасти","Неисправна"),
            "bundle":("Комплект плата + процессор","Всё за 14000 руб."),
            "multi":("Память","DDR4 8GB — 1500 ₽\nDDR4 16GB — 2500 ₽"),
            "accessory":("Кулер для Xeon","Новый"),
            "system":("Игровой ПК на Xeon","С видеокартой"),
            "unclear":("Материнская плата","Работоспособность не проверяли")}
        self.assertEqual(set(examples),set(offers.NAMES))
        for key,(title,body) in examples.items():
            with self.subTest(key=key):
                self.assertEqual(offers.classify(title,body)["kind"],key)

    def test_side_services_do_not_override_sale(self):
        for title,body in [
                ("RTX 3090 обмен/выкуп","Карта полностью рабочая. Выкупим вашу технику"),
                ("Видеокарта RTX 3060","Сохранилась коробка от карты"),
                ("RTX 3060","Скупка, продажа и обмен. Видеокарта без дефектов"),
                ("Видеокарта RTX 3060","Не ремонтировалась, неисправностей нет"),
                ("Xeon","Комплект полный, коробка в комплекте")]:
            self.assertEqual(offers.classify(title,body)["kind"],"product")

    def test_prices(self):
        rows=offers.price_rows("RTX 3060 12GB - 25 000 ₽\nRTX 3090 24GB — 120000р\n"
             "RTX 3060 доставка 800 руб.\nЧистка RTX 3090, обслуживание 1500 руб.\n"
             "Модель x10 160000 руб.\nМодель x15 5.000 руб.\n"
             "RTX 3050 10000 ₽ или 13000 ₽\nRTX 3090 продано 50000 ₽")
        self.assertEqual([p for _,p in rows],[25000,120000])
        x=offers.classify("Коробки от видеокарт","RTX 3060 - 500 ₽\nRTX 3090 - 600 ₽")
        self.assertEqual(x["kind"],"box")
        self.assertIn("multi",x["flags"])
        self.assertFalse(x["prices"])

    def test_price_options_are_not_single_prices(self):
        body="A4-3300 = 500p. / 600р.\nA4-3400 = 600p. / 700р."
        prediction=offers.classify("Процессоры",body)
        self.assertEqual(prediction["kind"],"multi")
        self.assertEqual(prediction["prices"],[])
        self.assertEqual(prediction["options"][0]["amounts"],[500,600])

    def test_separate_review(self):
        def sample(i,title,body):
            return dict(id=i,group=title,title=title,body=body,full=True)
        rows=[sample("1","RTX 3060","Проверено"),sample("2","RTX 3060","Проверка"),
              sample("3","RTX 3090","Проверено")]
        rows.extend(sample(str(i),"RTX "+str(i),"Рабочая "+str(i)) for i in range(4,9))
        train,reserved=split(rows,{"1":"product"})
        self.assertEqual(len(reserved),1)
        self.assertEqual(len(train),5)
        self.assertFalse({r["id"] for r in train}&{"1","2","3"})
