import hashlib, json, sqlite3, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import community
import snapshot_lock as lock

class SnapshotLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = b'{"source":"s","path":"p","revision":"r","blob_sha":"b"}\n'
        self.path = self.root / "sample.jsonl"
        self.path.write_bytes(self.data)
        self.manifest = {"lock_version":1,"schema_version":1,"files":[
            {"path":self.path.name,"rows":1,"sha256":hashlib.sha256(self.data).hexdigest()}]}
    def verify(self):
        return lock.verify(self.root, self.manifest, {"s"})
    def test_valid(self):
        self.assertEqual(self.verify(), {"files":1,"input_rows":1})
    def test_missing(self):
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,"missing"): self.verify()
    def test_mutated(self):
        self.path.write_bytes(self.data+b" ")
        with self.assertRaisesRegex(ValueError,"digest"): self.verify()
    def test_unlocked(self):
        (self.root/"another.jsonl").write_bytes(self.data)
        with self.assertRaisesRegex(ValueError,"unlocked"): self.verify()
    def test_duplicate(self):
        self.manifest["files"] *= 2
        with self.assertRaisesRegex(ValueError,"duplicate"): self.verify()
    def test_traversal(self):
        self.manifest["files"][0]["path"] = "../sample.jsonl"
        with self.assertRaisesRegex(ValueError,"invalid"): self.verify()
    def test_wrong_count(self):
        self.manifest["files"][0]["rows"] = 2
        with self.assertRaisesRegex(ValueError,"row count"): self.verify()
    def test_unknown_source(self):
        with self.assertRaisesRegex(ValueError,"provenance"):
            lock.verify(self.root,self.manifest,{"different"})
    def test_unknown_version(self):
        self.manifest["schema_version"] = 999
        with self.assertRaisesRegex(ValueError,"version"): self.verify()
    def test_replay(self):
        manifest=json.loads(lock.LOCK.read_text(encoding="utf-8"))
        self.assertGreaterEqual(lock.verify(community.BASE/"snapshots",manifest,set(community.sources()))["files"],15)
        a,b=self.root/"a.sqlite",self.root/"b.sqlite"
        community.build(community.BASE/"snapshots",a)
        community.build(community.BASE/"snapshots",b)
        self.assertEqual(lock.check_database(a,manifest),lock.check_database(b,manifest))
        with closing(sqlite3.connect(a)) as x, closing(sqlite3.connect(b)) as y:
            self.assertEqual(list(x.iterdump()),list(y.iterdump()))
            with x:
                x.execute("PRAGMA user_version=999")
        with self.assertRaisesRegex(ValueError,"version"):lock.check_database(a,manifest)
    def test_coverage_regression(self):
        db=self.root/"empty.sqlite"
        manifest=json.loads(lock.LOCK.read_text(encoding="utf-8"))
        with closing(sqlite3.connect(db)) as d:
            d.executescript(community.SCHEMA)
        with self.assertRaisesRegex(ValueError,"coverage regression"):lock.check_database(db,manifest)
