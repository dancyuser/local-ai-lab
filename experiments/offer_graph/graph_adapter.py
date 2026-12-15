"""Offline graph adapter for the pinned PR #32 scan ledger."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

import extract
from local_paths import private_path

HERE = Path(__file__).resolve().parent
APP_ID = 1330074178
GOOD = {'complete', 'partial'}
AVAILABILITY = {'listed', 'reserved', 'removed', 'unknown'}
TARGET_SKUS = {'3090-24': 'rtx3090-24', 'a5000': 'rtxa5000-24', 'h12ssl': 'h12ssl-i',
               '7302p': 'epyc7302p', 'kc3000-2': 'kc3000-2'}
RAW_FIELDS = {'listing_id', 'url', 'target', 'region', 'observed_at', 'seller_key',
              'verified', 'stock_quantity', 'headline', 'body'}
LOCAL_CYCLE_FIELDS = {'dataset', 'started_at', 'finished_at', 'statuses', 'listings'}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def text_sha(path):
    return sha(path.read_bytes().replace(b'\r\n', b'\n'))


class Canon:
    def __init__(self, root):
        self.root = root.resolve()
        for name, expected in read_json(HERE / 'pin.json')['sha256'].items():
            if text_sha(self.root / name) != expected:
                raise ValueError(f'PR #32 pin mismatch: {name}')
        sys.path.insert(0, str(self.root / 'scripts'))
        self.scan = importlib.import_module('market_scan')
        self.watch = self.scan.mw
        for module in (self.watch, self.scan):
            if Path(module.__file__).resolve().parent != self.root / 'scripts':
                raise ValueError('unexpected canonical module location')
        self.policy = self.watch.policy()
        self.watch.check_policy(self.policy)
        self.policy_hash = self.scan.digest(self.policy)
        self.targets = tuple(row['id'] for row in self.policy['targets'])


def connect(path, dataset, policy_hash):
    conn = sqlite3.connect(private_path(path))
    try:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        app = conn.execute('PRAGMA application_id').fetchone()[0]
        if (app, version) == (0, 0) and not conn.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone():
            conn.executescript((HERE / '001_local_graph.sql').read_text(encoding='utf-8'))
        elif (app, version) != (APP_ID, 1):
            raise ValueError('database is not the canonical-cycle graph store')
        with conn:
            conn.execute('INSERT OR IGNORE INTO workspace VALUES (1, ?, ?)', (dataset, policy_hash))
            if tuple(conn.execute('SELECT dataset,policy_hash FROM workspace').fetchone()) != (dataset, policy_hash):
                raise ValueError('dataset or policy mismatch; use a separate database')
    except Exception:
        conn.close()
        raise
    return conn


def extraction_version(revision):
    return extract.digest([revision, text_sha(Path(extract.__file__)), text_sha(Path(__file__)),
                           text_sha(HERE / 'pin.json'), extract.REGISTRY, extract.SCHEMA])


def variant_identity(listing_id, variant):
    composition = sorted((x['role'], x['sku'], x['quantity'], x['condition']) for x in variant['components'])
    label = extract.PREFIX.match(variant['anchor']['quote'])
    return extract.digest([listing_id, composition, label[0] if label else None])


def insert_price(conn, snapshot, version, variant, row):
    conn.execute('''INSERT INTO offer_price (snapshot_id,version,variant_id,kind,low_kopeks,high_kopeks,unit,
                   minimum_quantity,delivery,eligibility,currency,evidence) VALUES (?,?,?,?,?,?,?,?,?,?,'RUB',?)''',
                 (snapshot, version, variant, row['kind'], row['low_kopeks'], row['high_kopeks'], row['unit'],
                  row['minimum_quantity'], row['delivery'], row['eligibility'], extract.encode(row['evidence'])))


def normalize(conn, snapshot, listing_id, raw, version):
    prior = conn.execute('SELECT state FROM normalization WHERE snapshot_id=? AND version=?', (snapshot, version)).fetchone()
    if prior:
        return
    clean = {key: extract.sanitize(raw[key]) for key in ('headline', 'body')}
    results, reason = [], None
    for anchor in extract.anchors(clean['body']):
        try:
            proposal = extract.recognize(*anchor)
            extract.check_shape({'variants': [proposal]}, extract.SCHEMA)
            results.append((proposal, variant_identity(listing_id, proposal)))
        except ValueError:
            reason = 'unsupported_or_conflicting_description'
            proof, group = anchor
            results.append((dict(anchor=proof, alternative=group, components=[], prices=[]), None))
    if reason is None:
        try:
            extract.validate(clean['body'], {'variants': [variant for variant,_ in results]})
        except ValueError:
            reason = 'unsupported_or_conflicting_description'
    keys = Counter(key for _, key in results if key is not None)
    if any(count > 1 for count in keys.values()):
        reason = 'duplicate_variant_identity'
    at = utc_now()
    conn.execute('INSERT INTO normalization VALUES (?,?,?,?,?)',
                 (snapshot, version, at, extract.encode(clean), 'review' if reason else 'explicit'))
    if reason:
        conn.execute('INSERT INTO review_queue VALUES (?,?,?,?,NULL)', (snapshot, version, at, reason))
    else:
        conn.execute('UPDATE review_queue SET resolved_at=? WHERE snapshot_id=? AND resolved_at IS NULL', (at, snapshot))
    headline = extract.headline_price(clean['headline'])
    if headline:
        insert_price(conn, snapshot, version, None, headline)
    for position, (variant, stable_key) in enumerate(results):
        if keys[stable_key] > 1:
            stable_key = None
        group = variant['alternative']
        key = conn.execute('''INSERT INTO offer_variant (snapshot_id,version,ordinal,stable_key,parse_state,evidence,alternative)
                             VALUES (?,?,?,?,?,?,?)''', (snapshot, version, position, stable_key, 'explicit' if stable_key else 'review',
                             extract.encode(variant['anchor']), extract.encode(group) if group else None)).lastrowid
        for index, part in enumerate(variant['components']):
            conn.execute('INSERT INTO offer_component VALUES (?,?,?,?,?,?,?)', (key, index, part['sku'], part['role'],
                         part['quantity'], part['condition'], extract.encode(part['evidence'])))
        for price in variant['prices']:
            insert_price(conn, snapshot, version, key, price)


def ambiguous(row):
    return row | dict(sku_key='ambiguous', condition='unknown', identity='ambiguous', price_rub=None,
                      price_basis='unknown', quantity=None, delivery_rub=None, extras_rub=None,
                      flags=['bundle_contents_unknown', 'price_basis_unknown'])


def project(conn, canon, snapshot, version, raw):
    row = {key: raw[key] for key in ('url', 'observed_at', 'target', 'region', 'availability')}
    state = conn.execute('SELECT state FROM normalization WHERE snapshot_id=? AND version=?', (snapshot, version)).fetchone()[0]
    variants = conn.execute('SELECT id,alternative,stable_key FROM offer_variant WHERE snapshot_id=? AND version=?', (snapshot, version)).fetchall()
    if state != 'explicit' or len(variants) != 1 or variants[0]['alternative'] is not None:
        return ambiguous(row), 'ambiguous_variant'
    variant = variants[0]['id']
    parts = conn.execute('SELECT * FROM offer_component WHERE variant_id=?', (variant,)).fetchall()
    prices = conn.execute("SELECT * FROM offer_price WHERE variant_id=? AND kind<>'delivery'", (variant,)).fetchall()
    if len(parts) != 1 or len(prices) != 1:
        return ambiguous(row), 'ambiguous_composition_or_terms'
    part, price = parts[0], prices[0]
    if (part['sku'] != TARGET_SKUS.get(raw['target']) or part['condition'] == 'unknown' or part['quantity'] != 1
        or price['kind'] != 'exact' or price['eligibility'] is not None or price['minimum_quantity'] is not None
        or price['unit'] not in {'unit','lot'} or price['low_kopeks'] % 100):
        return ambiguous(row), 'outside_comparable_contract'
    # MW-02's cohort key omits price_basis. One item per canonical quote keeps totals comparable.
    row |= dict(sku_key=part['sku'], condition=part['condition'], identity='exact', price_rub=price['low_kopeks']//100,
                price_basis=price['unit'], quantity=1, delivery_rub=None, extras_rub=None, flags=[])
    delivery_rows = conn.execute("SELECT low_kopeks FROM offer_price WHERE variant_id=? AND kind='delivery'", (variant,)).fetchall()
    if price['delivery'] == 'included' and delivery_rows:
        return ambiguous(row), 'conflicting_delivery'
    if price['delivery'] == 'included':
        row['delivery_rub'] = 0
    elif price['delivery'] == 'excluded' and len(delivery_rows) == 1 and delivery_rows[0][0] % 100 == 0:
        row['delivery_rub'] = delivery_rows[0][0]//100
    cohort = extract.encode(canon.watch.cohort(row))
    listing = raw['listing_id']
    comparison_key = extract.digest([variants[0]['stable_key'], price['unit'], price['delivery']])
    conn.execute('INSERT OR IGNORE INTO listing_cohort VALUES (?,?,?)', (listing,cohort,comparison_key))
    original = conn.execute('SELECT comparison_key FROM listing_cohort WHERE listing_id=? AND cohort=?', (listing,cohort)).fetchone()[0]
    if original != comparison_key:
        return ambiguous(row), 'changed_composition_or_terms'
    return row, 'comparable'


def validate_raw(canon, cycle, dataset, as_of):
    if not isinstance(cycle, dict) or set(cycle) != LOCAL_CYCLE_FIELDS or cycle['dataset'] != dataset:
        raise ValueError('local capture fields or dataset')
    start, end = (canon.watch.utc(cycle[field]) for field in ('started_at', 'finished_at'))
    if not start < end <= as_of:
        raise ValueError('capture interval')
    statuses = cycle['statuses']
    if not isinstance(statuses, dict) or set(statuses) - set(canon.targets) or any(s not in canon.scan.STATUSES for s in statuses.values()):
        raise ValueError('invalid local coverage')
    if not isinstance(cycle['listings'], list):
        raise ValueError('local listings must be an array')
    rows = []
    for raw in cycle['listings']:
        if not isinstance(raw, dict) or set(raw) not in (RAW_FIELDS, RAW_FIELDS | {'availability'}):
            raise ValueError('local listing fields')
        availability = raw.get('availability', 'unknown')
        if (canon.watch.canonical(raw['url']) != raw['listing_id'] or raw['region'] not in ('spb','lenoblast','other_rf')
            or raw['target'] not in canon.targets or type(raw['verified']) is not bool
            or availability not in AVAILABILITY
            or not start <= canon.watch.utc(raw['observed_at']) <= end):
            raise ValueError('local listing identity, region, coverage or timestamp')
        if (('/test/' in raw['url']) != (dataset == 'fixture')):
            raise ValueError('fixture URL namespace mismatch')
        seller = raw['seller_key']
        if seller is not None and (not isinstance(seller,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', seller)):
            raise ValueError('seller key must be pseudonymous')
        canon.watch.int_or_null(raw['stock_quantity'])
        for key in ('headline','body'):
            extract.sanitize(raw[key])  # Validate bounds even when source coverage fails.
        rows.append(raw | {'observed_at': canon.watch.utc(raw['observed_at']).isoformat(), 'availability': availability})
    return dict(dataset=dataset, started_at=start.isoformat(), finished_at=end.isoformat(),
                statuses={target: statuses.get(target,'not_run') for target in canon.targets},
                listings=sorted(rows, key=lambda row: row['listing_id']))


def persist_snapshot(conn, raw):
    listing, seller = raw['listing_id'], raw['seller_key']
    conn.execute('INSERT OR IGNORE INTO listing VALUES (?,?)', (listing, seller))
    previous = conn.execute('SELECT seller_key FROM listing WHERE id=?', (listing,)).fetchone()[0]
    if previous != seller:
        raise ValueError('conflicting or unstable seller key for listing')
    payload = extract.encode({key: raw[key] for key in ('headline','body')})
    content_hash = sha(payload.encode('utf-8'))
    conn.execute('INSERT OR IGNORE INTO listing_snapshot (listing_id,content_hash,raw_json) VALUES (?,?,?)',
                 (listing, content_hash, payload))
    return conn.execute('SELECT id FROM listing_snapshot WHERE listing_id=? AND content_hash=?', (listing,content_hash)).fetchone()[0]


def archive_rows(conn):
    return [json.loads(row[0]) for row in conn.execute('SELECT envelope FROM scan_cycle ORDER BY started_at')]


def ingest(conn, canon, raw_cycle, dataset, as_of, version):
    raw_cycle = validate_raw(canon, raw_cycle, dataset, as_of)
    raw_digest = extract.digest(raw_cycle)
    started = raw_cycle['started_at']
    cycle_id = extract.digest([dataset, started])
    captured = []
    observations = []
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        stored_version = conn.execute('SELECT projection_version FROM scan_cycle LIMIT 1').fetchone()
        if stored_version and stored_version[0] != version:
            raise ValueError('canonical archive has a different projection version; use a separate database')
        previous = conn.execute('SELECT raw_digest,envelope FROM scan_cycle WHERE id=?', (cycle_id,)).fetchone()
        if previous:
            if previous['raw_digest'] != raw_digest:
                raise ValueError('conflicting immutable capture replay')
            return json.loads(previous['envelope'])
        tail = conn.execute('SELECT max(started_at) FROM scan_cycle').fetchone()[0]
        if tail and canon.watch.utc(started) <= canon.watch.utc(tail):
            raise ValueError('append must be chronological; replay from genesis in a new database for backfill')
        for raw in raw_cycle['listings']:
            snapshot = persist_snapshot(conn, raw)
            projection = 'source_withheld'
            if raw['verified'] and raw_cycle['statuses'][raw['target']] in GOOD:
                normalize(conn, snapshot, raw['listing_id'], raw, version)
                row, projection = project(conn, canon, snapshot, version, raw)
                observations.append(row)
            captured.append((cycle_id, raw['listing_id'], snapshot, raw['observed_at'], raw['target'],
                             raw['verified'], raw['stock_quantity'], projection))
        counts = Counter(row['target'] for row in observations)
        envelope = dict(schema=canon.scan.SCHEMA, started_at=started, finished_at=raw_cycle['finished_at'],
                        coverage=[dict(target=target,status=status,normalized_rows=counts[target])
                                  for target,status in raw_cycle['statuses'].items()], observations=observations)
        envelope = canon.scan.validate_cycle(envelope, canon.policy, as_of)
        canon.scan.replay(archive_rows(conn) + [envelope], canon.policy, as_of)
        conn.execute('INSERT INTO scan_cycle VALUES (?,?,?,?,?,?)',
                     (cycle_id,raw_digest,started,extract.encode(envelope),utc_now(),version))
        conn.executemany('INSERT INTO offer_observation VALUES (?,?,?,?,?,?,?,?)', captured)
    return envelope


def renormalize(conn, version):
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        rows = conn.execute('''SELECT DISTINCT s.* FROM listing_snapshot s JOIN offer_observation o ON o.snapshot_id=s.id
                               WHERE o.projection <> 'source_withheld' ORDER BY s.id''').fetchall()
        for row in rows:
            normalize(conn, row['id'], row['listing_id'], json.loads(row['raw_json']), version)


def export_archive(conn, canon, directory, version):
    if not re.fullmatch(r'[0-9a-f]{64}', version):
        raise ValueError('export requires an explicit projection version digest')
    dataset = conn.execute('SELECT dataset FROM workspace').fetchone()[0]
    destination = private_path(directory) / dataset / version
    rows = conn.execute('SELECT id,envelope,projection_version FROM scan_cycle ORDER BY started_at').fetchall()
    if any(row['projection_version'] != version for row in rows):
        raise ValueError('selected version has no complete canonical archive in this database')
    expected = {row['id'] + '.json' for row in rows}
    if {path.name for path in destination.glob('*.json')} - expected:
        raise ValueError('unrelated JSON already in canonical archive')
    destination.mkdir(parents=True, exist_ok=True)
    for row in rows:
        canon.scan.write_once(destination / (row['id'] + '.json'), json.loads(row['envelope']))
    return destination


def reports(conn, canon, directory, archive, day, as_of):
    directory = private_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for cmd, kind, name in [(['market_scan.py','daily','--day',day], 'daily', 'daily.json'),
                            (['market_statistics.py'], 'statistics', 'statistics.json')]:
        output = directory / name
        subprocess.run([sys.executable, '-X','utf8','-B',str(canon.root/'scripts'/cmd[0]), *cmd[1:],
                        '--archive',str(archive),'--as-of',as_of,'--out',str(output)], check=True)
        dataset = conn.execute('SELECT dataset FROM workspace').fetchone()[0]
        with conn:
            conn.execute('INSERT OR IGNORE INTO report VALUES (?,?,?,?)',
                         (sha(output.read_bytes()),kind,utc_now(),'fixture_only' if dataset=='fixture' else 'local_review_required'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--canon',type=Path,required=True)
    parser.add_argument('--db',type=Path,required=True)
    parser.add_argument('--dataset',choices=('fixture','real'),required=True)
    sub = parser.add_subparsers(dest='command',required=True)
    capture = sub.add_parser('ingest')
    capture.add_argument('input',type=Path,nargs='+')
    capture.add_argument('--as-of',required=True)
    capture.add_argument('--revision',default='rules-1')
    redo = sub.add_parser('renormalize')
    redo.add_argument('--revision',required=True)
    export = sub.add_parser('export')
    export.add_argument('--archive',type=Path,required=True)
    export.add_argument('--version',required=True)
    report = sub.add_parser('reports')
    report.add_argument('--archive',type=Path,required=True)
    report.add_argument('--out',type=Path,required=True)
    report.add_argument('--day',required=True)
    report.add_argument('--as-of',required=True)
    report.add_argument('--version',required=True)
    args = parser.parse_args()
    canon = Canon(args.canon)
    with closing(connect(args.db,args.dataset,canon.policy_hash)) as conn:
        if args.command=='ingest':
            version = extraction_version(args.revision)
            for path in args.input:
                result = ingest(conn,canon,read_json(private_path(path)),args.dataset,canon.watch.utc(args.as_of),version)
                print(extract.encode({'dataset':args.dataset,'started_at':result['started_at'],
                                      'version':version,'rows':len(result['observations'])}))
        elif args.command=='renormalize':
            renormalize(conn,extraction_version(args.revision))
        elif args.command=='export':
            print(export_archive(conn,canon,args.archive,args.version))
        else:
            archive = export_archive(conn,canon,args.archive,args.version)
            reports(conn,canon,args.out/args.dataset/args.version,archive,args.day,args.as_of)


if __name__=='__main__':
    main()
