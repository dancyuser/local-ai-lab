import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import avito_corrections as c


def sample(i,title,body=""):
    return dict(id=i,title=title,body=body,full=bool(body),group=title,
                text=c.ot.features(title,body))


class Feedback(unittest.TestCase):
    def test_feedback_bound_to_snapshot(self):
        row=sample("a","карта","работает")
        items={"a":row}
        edit=dict(id="a",hash=c.fingerprint(row),label="product")
        self.assertEqual(c.validate([edit],items,set()),{"a":"product"})
        for changes,blocked in [([edit],{"a"}),([edit,edit],set()),
                                ([dict(edit,label="spam")],set()),
                                ([dict(edit,hash="stale")],set())]:
            with self.assertRaises(ValueError):
                c.validate(changes,items,blocked)

    def test_weight_and_isolation(self):
        rows={str(i):sample(str(i),"плата "+str(i),"пример "+str(i)) for i in range(8)}
        held=[rows["0"],sample("x","плата 1"),sample("y","другая","пример 2")]
        rows["7"]["group"]="плата 3"
        labels=dict.fromkeys(rows,"product")
        labels["7"]="broken"
        train=c.prepare(rows,rows,labels,{"3"},held)
        self.assertEqual({r["id"] for r in train},{"3","4","5","6"})
        self.assertEqual(train[0]["weight"],4)

    def test_resolution(self):
        for title,body,label in [
            ("Рамка крепления кулера","для ПК","accessory"),
            ("Материнка X99 с дефектом","","broken"),
            ("RTX 3060","Продается только коробка","box"),
            ("Процессор Xeon E5-2620v3","Покупал комплектом с платой","product"),
            ("Процессоры","Xeon E5-2650 - 500 ₽\nXeon E5-2670 - 900 ₽","multi"),
            ("Материнка с процессором E5 2620v3","","bundle"),
            ("Запчасти для пк","","unclear")]:
            with self.subTest(title=title):
                self.assertEqual(c.infer(sample("i",title,body))[0],label)
