import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from qualification import canonical,interpolate,probe
class QualificationTest(unittest.TestCase):
    def test_url(self):
        self.assertEqual(canonical("https://github.com/a/b/?utm_source=x&run=2#L5"),"https://github.com/a/b?run=2#L5")
    def test_curve(self):
        self.assertEqual(interpolate([(4,10),(16,20)],8),15)
        self.assertIsNone(interpolate([(4,10),(16,20)],32))
    def test_reject_private(self):
        self.assertEqual(probe("https://127.0.0.1/")["retrieval"],"outside_allowlist")
