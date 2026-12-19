"""Offline regression checks and characterization of the current deployment rule."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_learning as learning
from avito_facets import inspect_offer, label


class LearningReview(unittest.TestCase):
    def test_manual_requires_current_text_and_unlocked_row(self):
        row = dict(id="test", title="RTX 3090", body="В рабочем состоянии", full=True)
        edit = dict(hash=learning.c.fingerprint(row), label="accessory")
        accepted = learning.resolve(row, edit)
        self.assertTrue(accepted["manual"])
        self.assertEqual(accepted["label"], "accessory")
        self.assertFalse(learning.resolve(row, edit, locked=True)["manual"])
        changed = dict(row, body="Не работает")
        result = learning.resolve(changed, edit)
        self.assertFalse(result["manual"])
        self.assertEqual(result["label"], "broken")

    def test_condition_overrides_product(self):
        for body, expected in [("Без проверки", "unclear"), ("Не включается", "broken")]:
            with self.subTest(body=body):
                self.assertEqual(label(inspect_offer("Видеокарта RTX 3090", body)), expected)

    def test_current_gate_blocks_empty_group_and_final_regression(self):
        stable = dict(total=5, old=4, new=4)
        for other in [dict(total=0, old=0, new=0), dict(total=5, old=4, new=3)]:
            self.assertFalse(learning.passes(dict(original=stable, fresh=other)))

    def test_gate_requires_both_sets_and_protects_raw_and_defects(self):
        rows=[dict(target=k,old=k,new=k,raw_old=k,raw_new=k) for k in ("product","broken","parts")]
        good=learning.metrics(rows)
        self.assertTrue(learning.passes(dict(original=good,fresh=good)))
        for bad in ({},{"original":good},dict(original=good,fresh=dict(good,raw_new=2)),
                    dict(original=good,fresh=dict(good,new_false=1))):
            self.assertFalse(learning.passes(bad))
        rows[1]["new"]="unclear"
        self.assertFalse(learning.passes(dict(original=good,fresh=dict(learning.metrics(rows),new=3))))

    def test_reserve_blind_by_id_and_normalized_text(self):
        r=dict(id="a",title="RTX 3090",body="Описание товара")
        ids,held=learning.reserve([], [r], {"a"}, {"a":dict(r,body="Новый текст")})
        self.assertEqual(ids,{"a"})
        for item in (dict(r,title="new",body=""),dict(r,id="b",body=""),
                     dict(id="b",title="other",body="НОВЫЙ  текст")):
            with self.assertRaises(ValueError):
                learning.verify_split([item],held)
        with self.assertRaises(ValueError):
            learning.reserve([], [r], {"a","b"})

    def test_cache_depends_on_model_and_labels(self):
        r=dict(id="a",title="RTX 3090",body="Описание")
        def key(model,k):
            return learning.evaluation_key([], [("original",{"a":r},{"a":k})], [r],model)
        self.assertNotEqual(key(1,"product"),key(2,"product"))
        self.assertNotEqual(key(1,"product"),key(1,"broken"))

    def test_late_defect_and_negation(self):
        title="Видеокарта RTX 3090"
        lead="Полностью исправна. "+"Текст. "*800
        self.assertEqual(inspect_offer(title,lead+"Не включается")["condition"],"broken")
        self.assertEqual(inspect_offer(title,"Не сломана. Полностью исправна.")["condition"],"working")
        self.assertNotEqual(inspect_offer(title,"Не полностью исправна.")["condition"],"working")
        self.assertEqual(inspect_offer(title,"Цена за штуку")["price_basis"],"за штуку")
        self.assertEqual(inspect_offer(title,"На выбор\nRTX 3090 - 140000 ₽\nRTX 3060 - 35000 ₽")["composition"],"multi")

    def test_training_pool_excludes_external_id_and_reserved_text(self):
        old = {str(i): dict(id=str(i), title=str(i), group=str(i),
                            body="пример " + str(i), full=True) for i in range(6)}
        current = dict(old, extra=dict(old["0"], id="extra", group="extra", body="новое"))
        reserved = [old["0"], dict(old["1"], id="hold", group="hold")]
        train = learning.c.prepare(old, current, dict.fromkeys(current, "product"), {}, reserved)
        self.assertEqual({r["id"] for r in train}, {"2", "3", "4", "5"})


if __name__ == "__main__":
    unittest.main()
