import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_evidence import enrich
from avito_facets import inspect_offer
from avito_recognition_replay import replay
from avito_price_audit import compare
from avito_target_resolution import resolve

NOW="2026-12-19T10:00:00+00:00"


def sample(**kw):
    return dict(dict(id="test",query="other",matched=False,category="gpu",target=None,
                     title="MSI Ventus 3X RTX 3090",region="rf",url="https://avito.ru/test",
                     status="в выдаче",last_seen=NOW,detail_at=NOW,last_price=120000,pending=False,
                     offer_type={"source":"detail","kind":"product"}),**kw)


class Evidence(unittest.TestCase):
    def test_replay(self):
        r=sample()
        base=compare([r],NOW)
        details={("test",NOW):dict(description="Полностью исправная.",attributes="Модель: RTX 3090 24G")}
        result,stats,changes=replay([r],base,details)
        self.assertEqual(stats["after"]["candidate"],1)
        self.assertEqual(changes[0]["target"],"3090-24")
        self.assertEqual(changes[0]["previous"],"unmatched")
        self.assertIsNone(result["groups"][0]["candidate_median"])
        with self.assertRaises(ValueError):
            replay([r],base,{("test","later"):details["test",NOW]})
        with self.assertRaises(ValueError):
            replay([r,r],base,details)

    def test_gpu_conflicts(self):
        r=sample(title="RTX 3090 24GB")
        for variant in ("RTX 3090 Ti 24GB","RTX 3090 12GB","RTX 3060 12GB"):
            self.assertIn("attribute_conflict",enrich(r,"Модель: "+variant,""))
        self.assertNotIn("model_title",enrich(sample(pending=True),"Модель: RTX 3090 24GB",""))

    def test_rdimm(self):
        fields=("Тип: DDR4\nФорм-фактор: RDIMM\nОбъём одного модуля, ГБ: 32\n"
                "Тактовая частота, МГц: 2666\nКоличество модулей в комплекте: 1")
        row=sample(category="ram",title="DDR4 32GB ECC REG")
        self.assertEqual(resolve(enrich(row,fields,""))["target"],"rdimm-32-2666")
        for attributes in (fields.replace("RDIMM","UDIMM"),fields.replace("32","16"),fields[:-1]+"2"):
            self.assertIn("attribute_conflict",enrich(row,attributes,""))

    def test_delivery_and_condition(self):
        self.assertTrue(inspect_offer("RTX 3090","Исправна. Самовывоз.")["delivery_refused"])
        self.assertFalse(inspect_offer("RTX 3090","Самовывоз или доставка.")["delivery_refused"])
        for body in ("IПолностью рабочий","Полностью исправная"):
            self.assertEqual(inspect_offer("RTX 3090",body)["condition"],"working")
        self.assertNotEqual(inspect_offer("RTX 3090","Не полностью исправная")["condition"],"working")

    def test_board_and_extreme(self):
        for title,key,category in (("Intel Core i7-6950X 3000 MHz","i7-6950x","cpu"),
                                   ("Atermiter X99V205","atermiter-v205","board")):
            self.assertEqual(resolve(sample(title=title,category=category))["target"],key)
        self.assertTrue(inspect_offer("Atermiter X99V205","В комплекте с процессором E5 2680 v4")["contains_bundle"])
        item=sample(title="i7-6950X",category="cpu")
        self.assertIn("attribute_conflict",enrich(item,"Модель: Core i7-5960X",""))
