import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_hourly as a


class Source:
    price = "36 000 ₽"

    def read(self, url, detail=False):
        if detail:
            return {"description": "<script>bad()</script> в наличии 3 шт.",
                    "attributes": "Бренд: MSI RTX 3060 12GB"}
        row = dict(title="RTX 3060 12 GB", price=self.price,
                   url="https://www.avito.ru/sankt-peterburg/gpu/item_123456?x=1",
                   author="Имя\n5,0\n·\n230 отзывов", rating="5,0")
        return [row, row]


class Hourly(unittest.TestCase):
    def setUp(self):
        self.db = a.database(":memory:")
        self.addCleanup(self.db.close)
        self.cfg = json.loads((a.HERE.parent / "marketplace/watch/avito.example.json").read_text(encoding="utf8"))
        self.assertTrue({g["id"] for g in a.policy()["targets"]} <= {g["id"] for g in self.cfg["groups"]})
        enabled = {g["id"] for g in self.cfg["groups"] if g["enabled"]}
        self.assertTrue({g["id"] for g in a.policy()["targets"] if g["category"] in
                         ("board","ram","cpu","bundle")} <= enabled)
        self.g = self.cfg["groups"][0]
        self.cfg["groups"] = [self.g]

    def test_filters(self):
        self.g.update(url="https://www.avito.ru/sankt-peterburg/gpu?f=x%2By&d=1&s=1",
                      filters={"pmin": 15000})
        args = parse_qs(urlsplit(a.search(self.cfg, self.g, 2)).query)
        self.assertEqual(args, dict(q=["RTX 3060 12GB"], p=["2"], f=["x+y"], d=["1"],
                                    s=["104"], pmax=["150000"], pmin=["15000"]))
        with self.assertRaises(ValueError):
            a.search(self.cfg, {"url": "https://www.avito.ru@example.org"})

    def test_scope(self):
        row = Source().read("")[0]
        for title in ["RTX 3060Ti", "RTX 3060 M нерабочая", "RTX 3050", "3060M"]:
            self.assertIsNone(a.card(dict(row, title=title), self.g, self.cfg))
        self.assertIsNone(a.card(dict(row, url=row["url"].replace("sankt-peterburg", "moskva")), self.g, self.cfg))
        self.assertIsNone(a.quantity({"description": "2 шт или 3 шт"}))
        self.assertIsNone(a.metrics({})["reviews"])
        self.assertEqual(a.metrics({"reviews":"0 отзывов"})["reviews"], 0)

    def test_history_and_privacy(self):
        source = Source()
        for run in (1, 2):
            self.db.execute("INSERT INTO scans VALUES(?,?,?,?)", (run, a.now(), "ok", "{}"))
            self.assertEqual(a.collect(self.db, run, self.cfg, source, {}), "ok")
            source.price = "29000"
        x, = a.snapshot(self.db, 2)
        self.assertEqual((x["price"], x["previous"], x["author"], x["reviews"], x["quantity_hint"]),
                         (29000, 36000, "Имя", 230, 3))
        files = {}
        with patch.object(a, "write", files.__setitem__):
            a.report(self.db)
            a.stage(self.db)
        self.assertNotIn("<script>", files["index.html"])
        self.assertNotIn("Имя", files["batch.jsonl"])
        self.assertNotIn("bad()", files["batch.jsonl"])
        a.validate(json.loads(files["batch.jsonl"]), a.policy())
        self.assertEqual(len(json.loads(files["latest.json"])["series"]), 2)

    def test_block_preserves_search(self):
        class BlockDetail(Source):
            def read(self, url, detail=False):
                if detail:
                    raise a.Blocked()
                return super().read(url)
        with self.assertRaises(a.Blocked):
            a.collect(self.db, 1, self.cfg, BlockDetail(), {})
        self.assertEqual(len(list(a.snapshot(self.db, 1))), 1)
        self.assertEqual(self.db.execute("select count(*) from details").fetchone()[0], 0)

    def test_local_price_check_after_redirect(self):
        source = Source()
        source.missing = ["pmax"]
        source.final_path = "/sankt-peterburg/gpu"
        for i, (price, expected) in enumerate([("150000", 1), ("150001", 0), ("Договорная", 0)], 1):
            source.price = price
            log = {}
            self.assertEqual(a.collect(self.db, i, self.cfg, source, log), "ok")
            self.assertEqual(log[self.g["id"]]["price_check"], "local")
            self.assertEqual(len(list(a.snapshot(self.db, i))), expected)
        self.assertFalse(a.price_matches(499, {"pmin":"500"}))
        self.assertTrue(a.price_matches(500, {"pmin":"500"}))

    def test_unverified_sort_and_delivery(self):
        source = Source()
        source.final_path = "/sankt-peterburg/gpu"
        source.missing = ["q", "s"]
        self.assertEqual(a.collect(self.db, 1, self.cfg, source, {}), "partial")
        self.assertEqual(len(list(a.snapshot(self.db, 1))), 1)
        source.missing = ["d"]
        self.assertEqual(a.collect(self.db, 2, self.cfg, source, {}), "partial")
        self.assertFalse(list(a.snapshot(self.db, 2)))

    def test_boxes_and_bundle(self):
        row = dict(target="3060-12",title="RTX 3060 12GB",price=35000,detail_at=a.now(),
                   attributes="Модель: NVIDIA RTX 3060 12GB")
        for text in ["Только коробка от RTX 3060", "Продам коробку без видеокарты",
                     "Кулер для RTX 3060, только вентилятор", "RTX 3060 на запчасти"]:
            self.assertFalse(a.assess(dict(row,description=text))["offers"])
        for text in ["Видеокарта RTX 3060. Коробка в комплекте.", "RTX 3060 в заводской упаковке"]:
            self.assertEqual(a.assess(dict(row, description=text))["offers"][0]["price"],35000)

    def test_multi_product(self):
        x = dict(id="123456",target="3090-24",title="RTX 3050/3080(Ti)/3090",price=25000,
                 detail_at=a.now(),url="https://www.avito.ru/test_123456",
                 description="RTX 3050 8GB 25 000 ₽\nRTX 3080 Ti 12GB 67000 руб.\nRТX 3090 24Gb❗140000₽\nОбслуживание:\nRTX 3050 8GB 500р.")
        self.assertEqual([o["price"] for o in a.assess(x)["offers"]],[140000])
        self.assertEqual([o["price"] for o in a.catalogue(x)],[25000,67000,140000])
        self.assertFalse(a.assess(dict(x,description="RTX 3050 / RTX 3090 25000 ₽"))["offers"])
