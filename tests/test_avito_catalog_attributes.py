import unittest
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_evidence import enrich
from avito_target_resolution import resolve
from avito_price_audit import exact_targets


class CatalogAttributes(unittest.TestCase):
    def test_joined_model_label(self):
        item=dict(category="board",title="Материнская плата",detail_at="now",offer_type={"kind":"product"},
                  offer_facts=dict(composition="unclear",mentions={"board":None}))
        fields="Производитель: Huananzhi\nМодельX99-8M\nСокет: LGA2011-3\nТип поддерживаемой памяти: DDR4"
        got=resolve(enrich(item,fields,"Полностью исправна"))
        self.assertEqual(got["target"],"huananzhi-x99-8m")
        self.assertEqual(got["offer_facts"]["composition"],"product")
        self.assertEqual(item["offer_facts"]["composition"],"unclear")
        for variant,body in [(fields,"В комплекте процессор"),(fields.replace("8M","8M PRO"),""),
                             (fields.replace("DDR4","DDR3"),""),(fields,"Под востановление")]:
            self.assertEqual(enrich(item,variant,body),item)

    def test_reduced_load_is_not_rdimm(self):
        fields="Тип: DDR4\nФорм-фактор: LRDIMM\nОбъём одного модуля, ГБ: 32\nТактовая частота, МГц: 2133\nКоличество модулей в комплекте: 1"
        item=dict(category="ram",title="Память DDR4 ECC 32GB",detail_at="now")
        good="ECC LRDIMM 2133 МГц"
        self.assertEqual(resolve(enrich(item,fields,good))["target"],"lrdimm-32-2133")
        for title,body in [(item["title"],"ECC RDIMM 2133 МГц"),(item["title"],"ECC LRDIMM"),
                           (item["title"]+" 2400",good),(item["title"],"Комплект "+good)]:
            self.assertFalse(resolve(enrich(dict(item,title=title),fields,body)).get("matched"))

    def test_suffixes(self):
        self.assertEqual(exact_targets("Supermicro X10DRi-T"),{"supermicro-x10dri-t"})
        self.assertEqual(exact_targets("Huananzhi X99-8M-F"),{"huananzhi-x99-8m-f"})
        self.assertEqual(exact_targets("AMD EPYC 7F72"),{"7f72"})
        self.assertFalse(exact_targets("AMD EPYC 7F72 под заказ"))
