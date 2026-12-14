import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from architecture_policy import validate

class ArchitecturePolicyTests(unittest.TestCase):
    def test_repository(self):
        self.assertEqual(validate(ROOT)["tier2_gpu_count"], 2)

    def mutated(self, path, change):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("builds/tiers.json", "marketplace/watch/targets.json", "docs/research-status.json"):
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, dest)
            status = json.loads((root / "docs/research-status.json").read_text())
            for row in status["workstreams"]:
                for name in row["evidence"]:
                    dest = root / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.touch()
            p = root / path
            data = json.loads(p.read_text())
            change(data)
            p.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                validate(root)

    def test_market_drift(self):
        self.mutated("marketplace/watch/targets.json", lambda d: d.update(primary_gpu_count=3))

    def test_tier_drift(self):
        self.mutated("builds/tiers.json", lambda d: next(r for r in d if r["id"] == "2").update(gpu_count=[2, 4]))

    def test_dependency_cycle(self):
        self.mutated("docs/research-status.json", lambda d: d["workstreams"][0].update(depends_on=[d["workstreams"][0]["id"]]))

    def test_missing_evidence(self):
        self.mutated("docs/research-status.json", lambda d: d["workstreams"][0].update(evidence=["missing.md"]))

    def test_duplicate_issue(self):
        self.mutated("docs/research-status.json", lambda d: d["workstreams"][1].update(issue=d["workstreams"][0]["issue"]))
