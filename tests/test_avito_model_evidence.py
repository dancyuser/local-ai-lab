import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_evidence import enrich
from avito_target_resolution import resolve


class ModelEvidence(unittest.TestCase):
    def identify(self, title, attrs, text="", category="ram"):
        return resolve(enrich(dict(title=title,category=category,detail_at="now",matched=False),attrs,text))

    def test_part_crosscheck(self):
        title="Память Micron MTA36ASF8G72PZ-2G9XYZ"
        text="МТА36АSF8G72РZ-2G9XYZ 64GB DDR4-2933МНz Registered ECC"
        fields="Количество модулей в комплекте: 1"
        self.assertEqual(self.identify(title,fields,text)["target"],"rdimm-64-2933")
        self.assertEqual(self.identify(title,fields,text+" Load Reduced DIMM")["target"],"lrdimm-64-2933")
        for extra,body in (("",text+" 32GB"),("",text.replace("XYZ","XYY")),("",text+" UDIMM"),
                           ("\nТип: DDR3",text),("\nФорм-фактор: RDIMM",text+" Load Reduced DIMM"),
                           ("\nТактовая частота, МГц: 3200",text)):
            self.assertFalse(self.identify(title,fields+extra,body)["matched"])

    def test_memory_stock(self):
        fields="Количество модулей в комплекте: 1\nТип: DDR4\nФорм-фактор: RDIMM\nОбъём одного модуля, ГБ: 64\nТактовая частота, МГц: 3200"
        self.assertTrue(self.identify("Samsung Micron 64GB DDR4",fields,"ECC")["attribute_conflict"])

    def test_epyc(self):
        attr="Модель: EPYC 7351P\nСокет: SP3 LGA"
        self.assertEqual(self.identify("AMD 7351P",attr,"EPYC 7351P","cpu")["target"],"7351p")
        self.assertFalse(self.identify("AMD 7351P",attr,"EPYC 7351","cpu")["matched"])
        self.assertTrue(self.identify("AMD EPYC 7713",attr,"","cpu")["attribute_conflict"])

    def test_variants_and_port_counts(self):
        for variant,tail in [("",""),(" Plus","-plus")]:
            row=self.identify("JGINYUE X99 Titanium D4"+variant,"","","board")
            self.assertEqual(row["target"],"jginyue-x99-titanium-d4"+tail)
        title="Supermicro X10DRi-T, 2xRJ45"
        self.assertEqual(self.identify(title,"","","board")["target"],"supermicro-x10dri-t")
        self.assertFalse(self.identify("2x "+title,"","","board")["matched"])
