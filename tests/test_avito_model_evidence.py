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

    def test_seller_and_specification_agree(self):
        title="Материнская плата SZMZ X99S D4 Plus"
        attrs="МодельX99S D4 Plus\nПроизводитель: SZMZ\nЧипсет: Intel Q87\nТип поддерживаемой памяти: DDR4\nСокет: LGA2011-3"
        self.assertEqual(self.identify(title,attrs,title,"board")["target"],"szmz-x99s-d4-plus")
        for name,spec,description in ((title+" + CPU",attrs,title),(title,attrs,""),(title,attrs.replace("Q87","X99"),title)):
            self.assertFalse(self.identify(name,spec,description,"board")["matched"])

    def test_lrdimm_sku_in_fields(self):
        attrs=("Количество модулей в комплекте: 1\nПроизводитель: Hynix\nТип: DDR4\n"
               "Форм-фактор: LRDIMM\nТактовая частота, МГц: 2666\nОбъём одного модуля, ГБ: 64\n"
               "Код производителя: HMAA8GL7AMR4N-VK")
        title="DDR4 64GB 2666MHz"
        body="DDR4 64GB 2666MHz ECC REG LRDIMM Hynix HMAA8GL7AMR4N-VK"
        self.assertEqual(self.identify(title,attrs,body)["target"],"lrdimm-64-2666")
        for alt in (body[:-1],body.replace("LRDIMM","RDIMM"),body.replace("2666","2133")):
            self.assertFalse(self.identify(title,attrs,alt)["matched"])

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

    def test_capacity_evidence(self):
        attrs="Модель: RTX 3060 Ti 8 GB"
        title="RTX 3060ti 8gb"
        self.assertEqual(self.identify(title,attrs,"RTX 3060Ti 12 ГБ","gpu")["attribute_conflict"],"gpu_memory")
        self.assertNotIn("attribute_conflict",self.identify(title,attrs,"RTX 3060 12 GB","gpu"))
        single="Объём одного модуля, ГБ: 8\nКоличество модулей в комплекте: 1"
        self.assertEqual(self.identify("DDR4 16ГБ",single,"2х8=16 ГБ")["attribute_conflict"],"memory_capacity")
        self.assertNotIn("attribute_conflict",self.identify("DDR4 16ГБ",single[:-1]+"2"))

    def test_cross_generation_conflicts(self):
        for chip in ("4244P","4484PX","9135"):
            row=self.identify("EPYC "+chip,"Модель: EPYC 7261","","cpu")
            self.assertEqual(row["attribute_conflict"],"cpu_variant")
        self.assertEqual(self.identify("X99E H55","Чипсет: Intel H81","","board")["attribute_conflict"],"board_chipset")
        self.assertEqual(self.identify("X99D4M4","Сокет: LGA1155","","board")["attribute_conflict"],"board_socket")
        self.assertEqual(self.identify("Supermicro X10SRW-F 2x1GbE","","","board")["target"],"supermicro-x10srw-f")

    def test_additional_memory_parts(self):
        attrs="Количество модулей в комплекте: 1"
        for part,form,memory in (("NT32GA72D4NBX3P-IX","Registered","rdimm"),
                                 ("CT64G4LFQ4266.36DD2","LRDIMM","lrdimm"),
                                 ("M386A8K40CM2-CVFC0","Load Reduced","lrdimm")):
            size="32" if part.startswith("NT") else "64"
            description=f"{part} DDR4 {size}GB 2666MHz ECC {form}"
            self.assertEqual(self.identify(part,attrs,description)["target"],f"{memory}-{size}-2666")
            self.assertFalse(self.identify(part,attrs,description+" UDIMM")["matched"])

    def test_generic_dimm_requires_repeated_manufacturer_code(self):
        attrs=("Количество модулей в комплекте: 1\nПроизводитель: Samsung\nТип: DDR4\n"
               "Форм-фактор: DIMM\nТактовая частота, МГц: 3200\nОбъём одного модуля, ГБ: 32\n"
               "Код производителя: M393A4K40EB3-CWEBY")
        title="Samsung 32GB"
        body="32GB DDR4 PC4-3200AA ECC RDIMM M393A4K40EB3-CWEBY"
        self.assertEqual(self.identify(title,attrs,body)["target"],"rdimm-32-3200")
        for alt in (body[:-1],body.replace("RDIMM","DIMM"),body.replace("3200","2133")):
            self.assertFalse(self.identify(title,attrs,alt)["matched"])
