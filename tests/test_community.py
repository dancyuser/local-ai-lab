import importlib.util, json, sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("community",ROOT/"scripts/community.py")
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class Pipeline(unittest.TestCase):
    def test_seed_database(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); dbp=root/"community.sqlite"
            counts=c.build(c.BASE/"snapshots",dbp)
            self.assertGreaterEqual(counts["benchmark_runs"],20)
            self.assertGreater(counts["benchmark_metrics"],60)
            self.assertGreaterEqual(counts["legacy_benchmarks"],132)
            self.assertGreaterEqual(counts["marketplace"],415)
            with closing(sqlite3.connect(dbp)) as d:
                self.assertEqual(d.execute("pragma foreign_key_check").fetchall(),[])
                self.assertEqual(d.execute("select count(*) from benchmark_runs where evidence_class='A'").fetchone()[0],0)
                self.assertEqual(d.execute("select count(*) from marketplace where budget_eligible=1").fetchone()[0],0)
                self.assertEqual(d.execute("select count(*) from paired_deltas").fetchone()[0],34)
                self.assertEqual(d.execute("select count(*) from measured_metrics where source_id=\'weights-wonders\'").fetchone()[0],107)
                self.assertEqual(d.execute("select count(*) from measured_metrics where source_id=\'openllmtest\'").fetchone()[0],25)
                self.assertEqual(d.execute("select count(*) from benchmark_runs where source_id=\'weights-wonders\' and status=\'failed_recall\'").fetchone()[0],1)
                self.assertEqual(d.execute("select count(*) from gpu_devices g join benchmark_runs r on g.system_id=r.system_id where r.source_path like '%bench-even3%'").fetchone()[0],3)
                self.assertEqual(d.execute("select count(*) from gpu_devices g join benchmark_runs r on g.system_id=r.system_id where r.source_path like '%bench-dualpg500%'").fetchone()[0],2)
                self.assertEqual(d.execute("select count(*) from measured_metrics where source_id='basalt' and actual_tokens is not null").fetchone()[0],0)
            summary=c.report(dbp,root/"report")
            ps=importlib.util.spec_from_file_location("platform_cohorts",ROOT/"scripts/platform_cohorts.py")
            platform=importlib.util.module_from_spec(ps);ps.loader.exec_module(platform)
            result=platform.run(dbp,root/"report")
            self.assertGreater(result["long_context_metric_rows"],30)
            self.assertTrue((root/"report/platform_observations.csv").is_file())
            self.assertEqual(summary["verified_boms"],0)
            self.assertTrue((root/"report/observations.csv").is_file())
            self.assertEqual(c.build(c.BASE/"snapshots",dbp),counts)
    def test_failed_rebuild_preserves_existing_database(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            dbp = root / "данные #%25.sqlite"
            with closing(sqlite3.connect(dbp)) as db, db:
                db.execute("CREATE TABLE prior_result (value TEXT)")
                db.execute("INSERT INTO prior_result VALUES ('keep me')")
            original = dbp.read_bytes()

            snapshots = root / "broken"
            snapshots.mkdir()
            (snapshots / "bad.jsonl").write_text("{", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                c.build(snapshots, dbp)
            self.assertEqual(dbp.read_bytes(), original)
            self.assertCountEqual(root.iterdir(), [dbp, snapshots])

            with patch.object(Path, "replace", side_effect=PermissionError("replacement blocked")):
                with self.assertRaisesRegex(PermissionError, "replacement blocked"):
                    c.build(c.BASE / "snapshots", dbp)
            self.assertEqual(dbp.read_bytes(), original)
            self.assertCountEqual(root.iterdir(), [dbp, snapshots])

            c.build(c.BASE / "snapshots", dbp)
            with closing(sqlite3.connect(dbp)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertGreater(db.execute("SELECT COUNT(*) FROM benchmark_runs").fetchone()[0], 0)
            self.assertCountEqual(root.iterdir(), [dbp, snapshots])

    def test_report_error_releases_database(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            dbp = root / "community.sqlite"
            c.build(c.BASE / "snapshots", dbp)
            out = root / "report"
            blocked = out / "observations.csv"
            blocked.mkdir(parents=True)
            try:
                c.report(dbp, out)
            except OSError as error:
                self.assertEqual(Path(error.filename), blocked)
                # Keep the traceback alive while checking the Windows file lock.
                dbp.rename(root / "renamed.sqlite")
            else:
                self.fail("report should fail when a CSV path is a directory")

    def test_schema_and_redaction(self):
        raw={"submitter":"name","notes":"private","engine_args":"--max-context 66661 --api-key xyz","gpus":[{"name":"RTX 5060 Ti","vram_gib":16,"serial":"secret"}],"decode_tps":10}
        clean=c.sanitize_basal(raw)
        self.assertEqual(clean["configured_context_tokens"],66661)
        self.assertNotIn("xyz",c.dump(clean))
        self.assertNotIn("serial",c.dump(clean))
        self.assertIsNone(c.sanitize_strata([{"custom":"schema"}]))
        self.assertIsNone(c.number(float("nan")))
        self.assertIsNone(c.number(-1))
        self.assertIsNone(c.number(True))
    def test_legacy_null_gpu_detail_and_agent(self):
        data={"schema":1,"machine":{"gpu":["MI50"],"gpu_detail":None,"storage":["NVMe"]},"results":{"chat":{"requests":None},"agent":{"turn_decode_tps":{"median":50},"hit_pct":70,"last_turn_prompt_tokens":{"median":12000}}}}
        clean=c.sanitize_strata(data)
        self.assertEqual(clean["machine"]["gpu_detail"],[])
        self.assertEqual(clean["results"]["agent"]["decode_tps"]["median"],50)
        with closing(sqlite3.connect(":memory:")) as db, db:
            db.execute("create table test(value text)")
            c.insert(db,"test",(["NVMe"],))
            self.assertEqual(json.loads(db.execute("select value from test").fetchone()[0]),["NVMe"])

    def test_custom_staging_no_output_text(self):
        raw=[{"label":"warmup","engine":{"decode_tok_s":1},"usage":{"prompt_tokens":1}},{"label":"sample","text":"private","engine":{"decode_tok_s":40,"prompt_tokens":1000,"reused":100,"prompt_ms":100},"usage":{"prompt_tokens":1000,"completion_tokens":128},"client_ttft_s":0.2}]
        result=c.sanitize_strata(raw)
        self.assertEqual(result["format"],"strata-custom-evidence-v1")
        self.assertEqual(len(result["samples"]),1)
        self.assertEqual(result["samples"][0]["prefill_tps"],9000)
        self.assertEqual(result["samples"][0]["actual_tokens"],1000)
        self.assertNotIn("private",c.dump(result))
        with closing(sqlite3.connect(":memory:")) as db, db:
            db.executescript(c.SCHEMA)
            c.insert(db,"benchmark_sources",("strata","https://example.org","adapter",None,"{}"))
            c.normalize(db,{"source":"strata","path":"x","blob_sha":"y","revision":"z","data":result})
            self.assertEqual(db.execute("select count(*) from staged_custom_samples").fetchone()[0],1)
            self.assertEqual(db.execute("select count(*) from benchmark_runs").fetchone()[0],0)

    def test_snapshot_idempotent(self):
        with tempfile.TemporaryDirectory() as t:
            dest=Path(t); a=c.snapshot(dest,"seed",[{"a":1}]); b=c.snapshot(dest,"seed",[{"a":1}])
            self.assertEqual(a,b)
            self.assertEqual(len(list(dest.glob("*.jsonl"))),1)
            self.assertNotEqual(a,c.snapshot(dest,"seed",[{"a":2}]))

if __name__=="__main__":unittest.main()
