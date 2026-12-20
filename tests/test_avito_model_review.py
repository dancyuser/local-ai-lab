import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))

from avito_model_review import explain, UNRESOLVED
from avito_recognition_replay import compare_catalogs, render_audit
from avito_facets import inspect_offer


class Review(unittest.TestCase):
    def test_query_not_evidence(self):
        cases=[
            ("i7-x99","Intel Core i7 3820","platform"),
            ("3060-12","RTX 3060 Ti","gpu"),
            ("x10","Supermicro X11DPH-T 2xLGA3647","platform"),
            ("epyc-other","AMD EPYC 7702 под заказ","order"),
            ("rdimm-32-3200","8GB ECC DDR4","capacity"),
            ("x99-other","X99 P3 DDR3","board"),
            ("x99-other","Запчасть","missing"),
        ]
        for query,title,code in cases:
            with self.subTest(title=title):
                row=dict(title=title,query=query)
                self.assertEqual(explain(row,"","")["code"],code)
                self.assertNotIn("matched",row)

    def test_board_discrepancies(self):
        for title,body,attrs in (
                ("X99 Dual v1.5","","МодельX99 Dual v1.2"),
                ("Плата","X99-P4","Сокет: AM5"),
                ("X99 P3 DDR3","","Тип поддерживаемой памяти: DDR4")):
            info=explain(dict(title=title,category="board"),body,attrs)
            self.assertEqual(info["code"],"conflict")
            self.assertTrue(info["evidence"])

    def test_model_cohort_not_just_changes(self):
        row=dict(id="1",title="<test>",tier="review",target="other",reason=UNRESOLVED)
        prior=dict(at="now",rows=[row,dict(row,id="2"),dict(row,id="3",reason="unrelated")])
        after=dict(prior,adaptive={},rows=[dict(row,reason="Плата",model_review=dict(code="board",from_unresolved=True,evidence=["<x>"])),
                                         dict(row,id="2",matched=True,target="rdimm-32-3200",reason="Состояние не подтверждено"),prior["rows"][2]])
        diff=compare_catalogs(prior,after)
        self.assertEqual(diff["model_results"],dict(board=1,matched=1))
        self.assertEqual(diff["after"]["unresolved"],1)
        html=render_audit(diff)
        self.assertNotIn("<test>",html)
        self.assertIn("&lt;x&gt;",html)
        self.assertIn("rdimm-32-3200",html)

    def test_conflicting_delivery_requires_review(self):
        facts=inspect_offer("Комплект","Тoлькo caмoвывозом, доставкой oтпрaвлю онли пп!")
        self.assertFalse(facts["delivery_refused"])
        self.assertTrue(facts["delivery_restricted"])

    def test_slot_count_is_not_ram_quantity(self):
        title="Материнская плата Supermicro X10SRW-F, 8xDDR4, 10xSATA"
        self.assertFalse(inspect_offer(title,title)["mentions"].get("ram"))
        self.assertEqual(inspect_offer(title,"В комплекте 8xDDR4 16GB")["mentions"]["ram"],8)

    def test_new_risks(self):
        self.assertTrue(inspect_offer("Плата","После прошивки плата не запустилась.")["defect"])
        self.assertTrue(inspect_offer("Процессор","Доставки в другие регионы нет.")["delivery_refused"])
