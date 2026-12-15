import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = ROOT / 'experiments' / 'offer_graph'
sys.path.insert(0, str(EXPERIMENT))
import graph_adapter as graph
import raw_intake


class OfferGraphContractTest(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.raw_db = self.private / 'raw.sqlite'

    def cli(self, script, *args):
        return subprocess.run(
            [sys.executable, '-X', 'utf8', '-B', str(EXPERIMENT / script), *map(str, args)],
            cwd=ROOT, capture_output=True, encoding='utf-8', timeout=15,
        )

    def raw(self, *args):
        result = self.cli('raw_intake.py', '--db', self.raw_db, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def capture(self, payload, **provenance):
        artifact = self.private / 'evidence.bin'
        manifest = self.private / 'provenance.json'
        artifact.write_bytes(payload)
        manifest.write_text(json.dumps({
            'source_type': 'authorized_local_file', 'source_ref': 'unit test',
            'authorization_ref': 'test-only', 'evidence_type': 'note',
            'completeness': 'partial', 'freshness': 'unknown', 'quality': 'direct',
            'evidence_available_at': '2020-01-02', 'evidence_available_at_precision': 'date',
        } | provenance), encoding='utf-8')
        return self.raw('import', '--artifact', artifact, '--provenance', manifest)

    def receipt(self):
        with closing(raw_intake.connect(self.raw_db)) as conn:
            return dict(conn.execute('''SELECT r.*, a.payload FROM raw_receipt r
                JOIN raw_artifact a ON a.content_sha256=r.content_sha256''').fetchone())

    def review(self, receipt_id):
        decision = self.private / 'decision.txt'
        decision.write_text('Checked the source evidence', encoding='utf-8')
        return self.raw('review', receipt_id, 'reviewed', '--decision-file', decision)

    def test_intake_preserves_bytes_and_date_precision_on_retry_and_review(self):
        payload = b'\x00\xff\r\n'
        added = self.capture(payload)
        self.assertEqual(added, {'receipt_id': 1, 'created': True, 'canonical_eligible': False})
        before = self.receipt()
        self.assertEqual(before['payload'], payload)
        self.assertEqual(before['content_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual((before['evidence_available_at'], before['evidence_available_at_precision']), ('2020-01-02', 'date'))
        self.assertIsNone(before['observed_at'])
        self.assertIsNone(before['listing_id'])
        self.assertTrue(before['recorded_at'])
        self.assertEqual(self.raw('queue')['queue'][0]['state'], 'pending')
        self.assertEqual(self.capture(payload), added | {'created': False})
        self.assertFalse(self.review(added['receipt_id'])['canonical_eligible'])
        self.assertEqual([row['state'] for row in self.raw('queue')['queue']], ['reviewed'])
        self.assertEqual(self.receipt(), before)

    def test_reviewed_evidence_is_separate_from_a_verified_graph_cycle(self):
        listing_id = '9000000101'
        body = 'RTX 3090 24GB б/у; цена 35000 ₽ за штуку'
        payload = f'test item {listing_id}\r\n{body}\r\n'.encode('utf-8')
        added = self.capture(payload, listing_id=listing_id, listing_id_evidence='first line',
                             evidence_available_at='2020-01-02T08:50:00+03:00', evidence_available_at_precision='instant')
        self.review(added['receipt_id'])
        evidence = self.receipt()
        self.assertEqual(evidence['content_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual((evidence['listing_id'], evidence['listing_id_evidence']), (listing_id, 'first line'))
        self.assertEqual((evidence['evidence_available_at'], evidence['evidence_available_at_precision']),
                         ('2020-01-02T05:50:00+00:00', 'instant'))
        self.assertIsNone(evidence['observed_at'])

        version = graph.extraction_version('rules-1')
        archive = self.private / 'archive'
        rejected = self.cli('graph_adapter.py', '--canon', ROOT, '--db', self.raw_db, '--dataset', 'fixture',
                            'export', '--archive', archive, '--version', version)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('database is not the canonical-cycle graph store', rejected.stderr)
        self.assertFalse(archive.exists())

        # Model the operator's check of the excerpt and ID. The independent cycle supplies its observation time.
        self.assertEqual(evidence['payload'].splitlines()[0].decode('utf-8'), f"test item {evidence['listing_id']}")
        self.assertIn(body.encode('utf-8'), evidence['payload'])
        row = {
            'listing_id': evidence['listing_id'], 'url': f'https://www.avito.ru/test/fake_gpu_{listing_id}',
            'target': '3090-24', 'region': 'spb', 'headline': '', 'body': body,
            'observed_at': '2020-01-03T08:02:00Z', 'verified': False, 'availability': 'listed',
            'seller_key': None, 'stock_quantity': None,
        }
        cycle = {
            'dataset': 'fixture', 'started_at': '2020-01-03T08:00:00Z', 'finished_at': '2020-01-03T08:05:00Z',
            'statuses': {row['target']: 'complete'}, 'listings': [row],
        }
        canon = graph.Canon(ROOT)
        as_of = canon.watch.utc('2020-01-03T10:00:00Z')
        with closing(graph.connect(self.private / 'graph.sqlite', 'fixture', canon.policy_hash)) as conn:
            with self.assertRaisesRegex(ValueError, 'local capture fields'):
                graph.ingest(conn, canon, evidence, 'fixture', as_of, version)
            with self.assertRaisesRegex(ValueError, 'capture interval'):
                graph.ingest(conn, canon, cycle, 'fixture', canon.watch.utc(row['observed_at']), version)
            withheld = graph.ingest(conn, canon, cycle, 'fixture', as_of, version)
            self.assertEqual(withheld['observations'], [])
            self.assertEqual(conn.execute('SELECT count(*) FROM normalization').fetchone()[0], 0)

            observed_at = '2020-01-03T09:02:00+00:00'
            confirmed = cycle | {
                'started_at': '2020-01-03T09:00:00Z', 'finished_at': '2020-01-03T09:05:00Z',
                'listings': [row | {'verified': True, 'observed_at': observed_at}],
            }
            envelope = graph.ingest(conn, canon, confirmed, 'fixture', as_of, version)
            [observation] = envelope['observations']
            self.assertEqual(canon.watch.canonical(observation['url']), evidence['listing_id'])
            self.assertEqual((observation['observed_at'], observation['price_rub']), (observed_at, 35000))
            [snapshot] = conn.execute('SELECT raw_json, content_hash FROM listing_snapshot').fetchall()
            self.assertEqual(json.loads(snapshot['raw_json']), {'headline': '', 'body': body})
            self.assertEqual(snapshot['content_hash'], hashlib.sha256(snapshot['raw_json'].encode('utf-8')).hexdigest())
            self.assertNotEqual(snapshot['content_hash'], evidence['content_sha256'])
        self.assertEqual(self.receipt(), evidence)


if __name__ == '__main__':
    unittest.main()
