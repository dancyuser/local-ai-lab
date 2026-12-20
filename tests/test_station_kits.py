import json
import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from station_kits import evaluate
import avito_kits as kits
import station_kits as station

class TestStationKits(unittest.TestCase):
    def test_example(self):
        parts={"board":1,"cpu":1,"ram":4,"fan":1}
        r=evaluate(27000,parts,parts,{k:(p,p) for k,p in zip(parts,[6000,3000,6000,1500])})
        self.assertEqual(r["savings"],[7500,7500])
        self.assertEqual(r["discount_pct"],[21.74,21.74])
    def test_partial(self):
        r=evaluate(100,{"cpu":1,"fan":1},{"cpu":1,"board":1},{"cpu":(70,90),"board":(20,40)})
        self.assertEqual(r["inferred_unit_residual"],{"fan":[10,30]})
        self.assertEqual(r["surplus"],[0,None])
        self.assertEqual(r["lot_plus_missing"],[120,140])
        self.assertEqual(r["conclusion"],"no_saving")
    def test_open(self):
        self.assertEqual(evaluate(1,{"x":1},{"x":1},{})["conclusion"],"uncertain")
        with self.assertRaises(ValueError):
            evaluate(1,{"x":-1},{},{})

class TestKitRecognition(unittest.TestCase):
    def test_doubtful_origin_blocks_even_a_working_reference(self):
        from avito_observation_quality import conflict
        item = dict(price=2500,title="Процессор Xeon E5-2680 v4",category="cpu",
                    rating=4.9,city="sankt-peterburg")
        self.assertTrue(station.standalone(item,dict(description="Полностью исправен.")))
        body = "Полностью исправен. Подлинность не гарантирую."
        self.assertIsNone(station.standalone(item,dict(description=body)))
        self.assertEqual(conflict(2500, "2500", item["title"], body), "risk")

    def test_extra_board_cpu_and_explicit_pack(self):
        for title in ("Материнская плата X99 с Xeon E5-2640v4",
                      "X99 P4 с Intel Xeon E5-2630V4",
                      "Asus Z10PA-D8 + 2x Xeon E5 2680v4 комплект",
                      "Gigabyte MZ32-AR1 + Epyc 7d12 (комплект)"):
            with self.subTest(title=title):
                self.assertTrue(kits.parts(title)["cpu"])
        for title in ("DDR4 32Гб (2 по 16Гб) ECC Reg", "DDR4 2×16Гб", "DDR4 2 планки по 16 ГБ"):
            self.assertEqual(kits.parts(title)["family"],"Набор памяти")
            self.assertEqual(station.module_pack(kits.normalize(title),{}),(2,16))
        self.assertFalse(kits.parts("Плата X99 для Xeon 2670v3"))
        self.assertFalse(kits.parts("Плата X99 с Xeon 2670v3 под ремонт"))

    def test_price_context(self):
        for desc in ("Цена указана за всё", "Продаю одним лотом", "Только вместе, отдельно не продаю",
                     "Цена за комплект 14\u00a0000 ₽"):
            self.assertTrue(kits.whole_price(desc,14000),desc)
        for desc in ("Цена за комплект 15 000 ₽", "Цена за комплект 14 000 ₽, отдельно 7000 ₽",
                     "Продаю комплектом, цена за одну", "Цена не за комплект", "За 1 шт, только вместе",
                     "Не продаю комплектом", "цена за 1 планку, за все по договоренности"):
            self.assertFalse(kits.whole_price(desc,14000),desc)

    def test_same_card(self):
        x = dict(price=14000,title="Память DDR4")
        self.assertTrue(kits.same_card(x,dict(currentPrice="14\u00a0000 ₽",currentTitle="Память  ddr4")))
        for d in (dict(currentPrice="16 000 ₽"),dict(currentTitle="Лот"),
                  dict(currentPrice="от 14 000 ₽"), dict(price=7000)):
            self.assertFalse(kits.same_card(x,d))

    def test_separate_parts(self):
        for category, title, key in [
            ("cpu","Intel Xeon E5-2690v3 LGA2011-3","E5-2690v3"),
            ("cpu","Процессор AMD EPYC 7K62","EPYC-7K62"),
            ("board","Материнская плата Huananzhi X99 F8D","board:HUANANZHIX99F8D"),
            ("ram","DDR4 32GB 3200 ECC Reg","class:DDR4-RDIMM-32GiB-3200"),
            ("ram","ОЗУ 16GB DDR4 M393A2G40DB0-CPB","part:M393A2G40DB0-CPB")]:
            x = dict(title=title,category=category,rating=4.7,price=150000,delivery=True)
            d = dict(description="Исправно")
            self.assertEqual(station.standalone(x,d),key,title)
            for bad in [dict(rating=4.69),dict(delivery=False),dict(seller_issue=True),
                        dict(mixed=True),dict(price=150001),dict(rating=None)]:
                self.assertIsNone(station.standalone(dict(x,**bad),d))
            for desc in ("на запчасти","В наличии 2 шт", "Также есть E5-2666v4 за 1200 ₽","цена за комплект",
                         "Работоспособность под вопросом", "Не работают два слота", "В комплекте отдам процессор"):
                self.assertIsNone(station.standalone(x,dict(description=desc)),desc)

    def test_many_and_unreliable(self):
        for category,title in [("ram","DDR4 32GB 3200 2 по 16 ECC Reg"),
                               ("cpu","Сборка на Xeon 2673 v3 DDR3"),
                               ("cpu","2x Xeon E5-2680v4"), ("cpu","Кулер для Xeon E5-2680v4"),
                               ("board","X99"),("cpu","Xeon E5-2680v4 или E5-2690v3")]:
            x = dict(title=title,category=category,rating=5,price=100,delivery=True)
            self.assertIsNone(station.standalone(x,dict(description="Работает")),title)
        pack = dict(title="DDR4 2x16GB 3200 ECC REG",detail={},family="Набор памяти")
        self.assertEqual(station.basket(pack),{"class:DDR4-RDIMM-16GiB-3200":2})
        pack["detail"]["attributes"]="Количество модулей в комплекте: 4"
        self.assertEqual(station.basket(pack),{})
        self.assertEqual(station.basket(dict(title="Комплект X99 dual + Xeon E5-2680v4",detail={},family="X99")),{})
        pair = dict(title="Комплект X99 dual + 2x Xeon E5-2680v4",detail={},family="X99")
        self.assertEqual(station.basket(pair),{"E5-2680v4":2,"rest_of_lot":1})
        pair["detail"]["description"]="В комплекте один процессор"
        self.assertEqual(station.basket(pair),{})

    def test_report_uses_unique_ids_and_names(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
          CREATE TABLE seen(run,id,at,data,target);
          CREATE TABLE details(run,id,at,data);
          CREATE TABLE kits(run,id,at,data);
        """)
        db.execute("PRAGMA query_only=ON")
        self.assertEqual(station.report(db)["profiles"],{})
        db.execute("PRAGMA query_only=OFF")
        at = "2026-12-20T12:00:00+00:00"
        def add(run,lid,name,price):
            item = dict(title="Xeon E5-2680v4",category="cpu",rating=4.7,delivery=True,
                        id=lid,author=name,price=price,at=at)
            db.execute("insert into seen values(?,?,?,?,?)",(run,lid,at,json.dumps(item),"target"))
            db.execute("insert into details values(?,?,?,?)",
                       (run,lid,at,json.dumps(dict(description="Работает"))))
        add(0,"aa","А",1000)
        add(1,"aa","А",1200)
        add(1,"bb","Б",1500)
        add(2,"cc","Б",1250)
        x = dict(id="kit",title="Комплект X99 + Xeon E5-2680v4",price=3500,at=at,
                 url="https://www.avito.ru/sankt-peterburg/fixture",rating=5,conflict=False)
        x.update(kits.parts(x["title"]))
        db.execute("insert into kits values(?,?,?,?)",(2,"kit",at,json.dumps(x)))
        db.execute("insert into details values(?,?,?,?)",
                   (2,"kit",at,json.dumps(dict(description="Цена за комплект"))))
        self.assertIsNone(station.report(db)["profiles"]["E5-2680v4"]["bounds"])
        add(2,"dd","В",1300)
        db.execute("PRAGMA query_only=ON")
        result = station.report(db)
        self.assertEqual(result["profiles"]["E5-2680v4"]["n"],4)
        self.assertEqual(result["profiles"]["E5-2680v4"]["bounds"],[1200,1500])
        self.assertEqual(result["with_reference"],1)
        e = result["estimates"][0]
        self.assertEqual(e["inferred_unit_residual"],{"rest_of_lot":[2000,2300]})
        self.assertEqual(e["conclusion"],"uncertain")
        db.execute("PRAGMA query_only=OFF")
        newer="2026-12-20T12:10:00+00:00"
        x = dict(title="Xeon E5-2680v4",category="cpu",price=1100)
        db.execute("insert into seen values(?,?,?,?,?)",(2,"aa",newer,json.dumps(x),"target"))
        x["price"]=1500
        db.execute("insert into seen values(?,?,?,?,?)",(2,"bb",newer,json.dumps(x),"target"))
        db.execute("PRAGMA query_only=ON")
        profile = station.report(db)["profiles"]["E5-2680v4"]
        self.assertEqual(profile["n"],3)
        self.assertIsNone(profile["bounds"])
