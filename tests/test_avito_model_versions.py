"""Offline checks for explicit model recovery and independent scoring."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_model_versions as versions

l = versions.training
MODEL = dict(classes=["product", "parts", "broken"], vocabulary={}, idf=[],
             weights=[[], [], []], bias=[1, 0, 0])


class Versions(unittest.TestCase):
    def test_restore_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(l.c.a, "HOME", Path(tmp)), patch.object(l, "W", Path(tmp)/"learning"):
            l.W.mkdir()
            old = dict(MODEL, bias=[0, 0, 1])
            l.c.a.write("offer-model.json", l.c.a.dump(old))
            key = l.archive(MODEL)
            restored = versions.restore(key)
            self.assertEqual(l.load("versions/"+restored["before"]+".json"), old)
            self.assertEqual(l.c.ot.load_model(Path(tmp)/"offer-model.json"), MODEL)
            l.save("versions/"+key+".json", old)
            for invalid in [key,"../versions","0"*64]:
                with self.assertRaises(ValueError):
                    versions.restore(invalid)

    def test_independent(self):
        item = dict(id="1", title="RTX 3090", body="работает", full=True)
        result = versions.blind_score(MODEL, [item], {"1":"product"})
        self.assertEqual(result["raw_correct"], 1)
        with self.assertRaises(ValueError):
            versions.blind_score(MODEL,[item,item],{"1":"product"})
