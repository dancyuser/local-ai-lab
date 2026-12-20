import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from avito_recognition_replay import compare_catalogs
from avito_facets import inspect_offer


class SnapshotCheck(unittest.TestCase):
    def test_replay_rejects_changed_evidence(self):
        row=dict(id="test",tier="review",target="other",reason="unknown",title="CPU",price=1000)
        first=dict(at="2026-12-19T21:21:57Z",rows=[row])
        final=dict(first,adaptive={},rows=[dict(row,tier="strict")])
        delta=compare_catalogs(first,final)
        self.assertEqual(delta["retained_strict"],0)
        self.assertEqual(delta["changes"][0]["before"],"review")
        for changed in (dict(final,at="later"),dict(final,rows=[]),dict(final,rows=[row,row]),
                        dict(final,rows=[dict(row,price=900)])):
            with self.assertRaises(ValueError):
                compare_catalogs(first,changed)

    def test_boot_claim_does_not_override_failure(self):
        for defect in ("Картинки нету", "Изображение не выводится", "Планка не видится в биосе"):
            facts=inspect_offer("Плата X99","Полностью рабочая. "+defect)
            self.assertNotEqual(facts["condition"],"working")
