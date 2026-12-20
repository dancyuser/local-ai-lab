from contextlib import closing
import sys, tempfile, sqlite3, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import community
import stage2

class Stage2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.db=Path(cls.tmp.name)/"community.sqlite"
        community.build(community.BASE/"snapshots",cls.db)
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()
    def test_checkpoint(self):
        result=stage2.run(self.db,Path(self.tmp.name)/"out")
        self.assertEqual(result["priority_links"],81)
        self.assertEqual(result["raw_files"],64)
        self.assertEqual(result["raw_samples"],826)
        self.assertEqual(result["bound_files"],18)
        self.assertEqual(result["bound_samples"],356)
        self.assertEqual(result["aggregate_members"],134)
        self.assertEqual(result["metadata_only_samples"],222)
        self.assertEqual(result["raw_promoted_to_benchmark_runs"],0)
        self.assertEqual(result["primary_states"],{"numeric_subset":9,"qualitative_subset":14,"blocked":6,"pending":52})
    def test_tampered_identity(self):
        b=stage2.load("raw-bindings-stage2.json")["bindings"]
        b[0]["blob_sha"]="invalid"
        with closing(sqlite3.connect(self.db)) as d:
            d.row_factory=sqlite3.Row
            with self.assertRaisesRegex(ValueError,"raw identity"):stage2.bind_raw(d,b)
    def test_overlapping_indices(self):
        b=stage2.load("raw-bindings-stage2.json")["bindings"]
        b[0]["groups"]*=2
        with closing(sqlite3.connect(self.db)) as d:
            d.row_factory=sqlite3.Row
            with self.assertRaisesRegex(ValueError,"overlapping"):stage2.bind_raw(d,b)
    def test_median_mismatch(self):
        with self.assertRaisesRegex(ValueError,"median mismatch"):
            stage2.verify_group([{"actual_tokens":69,"decode_tps":5}], [{"actual_tokens":69,"metric":"decode","value":1}], "single_request")
    def test_stage2_no_raw_promotion(self):
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("select count(*) from benchmark_runs").fetchone()[0],1073)
            self.assertEqual(db.execute("select count(*) from benchmark_metrics").fetchone()[0],9451)
            self.assertEqual(db.execute("select count(*) from paired_deltas").fetchone()[0],34)
            self.assertEqual(db.execute("select count(*) from benchmark_metrics where metric='wall_joules' and run_id in (select id from benchmark_runs where source_id='sage-results')").fetchone()[0],0)
