"""Record one already-authorized local artifact without parsing or projecting it."""

import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from local_paths import private_path


APP_ID = 1330074177
SCHEMA = Path(__file__).with_name('raw_schema.sql')
CHOICES = {
    'source_type': {'authorized_local_file'},
    'evidence_type': {'image', 'export', 'document', 'note', 'unknown'},
    'completeness': {'complete', 'partial', 'unknown'},
    'freshness': {'current', 'historical', 'unknown'},
    'quality': {'direct', 'derived', 'unknown'},
    'evidence_available_at_precision': {'instant', 'date', 'unknown'},
}
PROVENANCE = ('source_type', 'source_ref', 'authorization_ref', 'evidence_type', 'completeness', 'freshness',
              'quality', 'evidence_available_at', 'evidence_available_at_precision', 'observed_at', 'listing_id', 'listing_id_evidence')
OPTIONAL = {'evidence_available_at', 'observed_at', 'listing_id', 'listing_id_evidence'}


def connect(path):
    conn = sqlite3.connect(private_path(path))
    try:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA synchronous=FULL')
        app = conn.execute('PRAGMA application_id').fetchone()[0]
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if (app, version) == (0, 0) and not conn.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone():
            conn.executescript(SCHEMA.read_text(encoding='utf-8'))
        elif (app, version) != (APP_ID, 1):
            raise ValueError('database is not the raw intake store')
    except Exception:
        conn.close()
        raise
    return conn


def required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} requires nonempty text')
    return value


def normalize_instant(value, field, recorded_at):
    text = required_text(value, field)
    epoch = datetime.fromisoformat(text.replace('Z', '+00:00'))
    if epoch.utcoffset() is None or epoch > recorded_at:
        raise ValueError(f'{field} must have an offset and cannot follow recording time')
    return epoch.astimezone(timezone.utc).isoformat()


def checked_provenance(raw, recorded_at):
    fields = set(PROVENANCE)
    if not isinstance(raw, dict) or not fields - OPTIONAL <= raw.keys() <= fields:
        raise ValueError('raw intake provenance fields do not match the contract')
    result = dict.fromkeys(PROVENANCE) | raw
    for field, allowed in CHOICES.items():
        if not isinstance(result[field], str) or result[field] not in allowed:
            raise ValueError(f'unknown {field}')
    for field in ('source_ref', 'authorization_ref'):
        required_text(result[field], field)
    available = result['evidence_available_at']
    precision = result['evidence_available_at_precision']
    if precision == 'instant':
        result['evidence_available_at'] = normalize_instant(available, 'evidence_available_at', recorded_at)
    elif precision == 'date':
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', required_text(available, 'evidence_available_at')):
            raise ValueError('evidence_available_at must be a calendar date at date precision')
        result['evidence_available_at'] = date.fromisoformat(available).isoformat()
    elif available is not None:
        raise ValueError('unknown evidence availability must be null')
    observed = result['observed_at']
    if observed is None:
        if result['freshness'] != 'unknown':
            raise ValueError('observed_at is required to assert freshness')
    else:
        result['observed_at'] = normalize_instant(observed, 'observed_at', recorded_at)
    listing = result['listing_id']
    proof = result['listing_id_evidence']
    if listing is None:
        if proof is not None:
            raise ValueError('listing_id_evidence requires a source listing ID')
    elif not isinstance(listing, str) or not re.fullmatch(r'[0-9]{6,15}', listing):
        raise ValueError('invalid source-supplied listing ID')
    else:
        required_text(proof, 'listing_id_evidence')
    return result


def import_artifact(conn, payload, provenance):
    """Commit exact bytes, provenance and a pending queue record together."""
    now = datetime.now(timezone.utc)
    metadata = checked_provenance(provenance, now)
    recorded_at = now.isoformat()
    content_sha = hashlib.sha256(payload).hexdigest()
    identity = json.dumps([content_sha, metadata], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    receipt_sha = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        previous = conn.execute('SELECT id FROM raw_receipt WHERE receipt_sha256=?', (receipt_sha,)).fetchone()
        if previous:
            return previous['id'], False
        conn.execute('INSERT OR IGNORE INTO raw_artifact VALUES (?,?)', (content_sha, payload))
        receipt_id = conn.execute('''INSERT INTO raw_receipt (receipt_sha256,content_sha256,source_type,source_ref,
            authorization_ref,evidence_type,completeness,freshness,quality,evidence_available_at,evidence_available_at_precision,
            observed_at,listing_id,listing_id_evidence,recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (receipt_sha, content_sha, *(metadata[field] for field in PROVENANCE), recorded_at)).lastrowid
        conn.execute("INSERT INTO intake_queue VALUES (?, 'pending', ?, NULL, NULL)", (receipt_id, recorded_at))
    return receipt_id, True


def decide(conn, receipt_id, state, note):
    if state not in {'reviewed', 'rejected'}:
        raise ValueError('unknown review outcome')
    required_text(note, 'decision')
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        updated = conn.execute('''UPDATE intake_queue SET state=?, decided_at=?, decision=?
                                  WHERE receipt_id=? AND state='pending' ''',
                               (state, datetime.now(timezone.utc).isoformat(), note, receipt_id))
        if updated.rowcount != 1:
            raise ValueError('receipt is missing or review is already recorded')


def show_queue(conn):
    return [dict(row) for row in conn.execute('''SELECT r.id AS receipt_id, r.evidence_type, r.completeness,
        r.freshness, r.quality, r.evidence_available_at, r.evidence_available_at_precision, r.observed_at,
        r.recorded_at, r.listing_id IS NOT NULL AS has_listing_id, q.state
        FROM raw_receipt r JOIN intake_queue q ON q.receipt_id=r.id ORDER BY r.id''')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    importer = commands.add_parser('import')
    importer.add_argument('--artifact', type=Path, required=True)
    importer.add_argument('--provenance', type=Path, required=True)
    commands.add_parser('queue')
    review = commands.add_parser('review')
    review.add_argument('receipt_id', type=int)
    review.add_argument('state', choices=('reviewed', 'rejected'))
    review.add_argument('--decision-file', type=Path, required=True)
    args = parser.parse_args()
    with closing(connect(args.db)) as conn:
        if args.command == 'import':
            manifest = json.loads(private_path(args.provenance).read_text(encoding='utf-8-sig'))
            payload = private_path(args.artifact).read_bytes()
            receipt_id, created = import_artifact(conn, payload, manifest)
            result = {'receipt_id': receipt_id, 'created': created, 'canonical_eligible': False}
        elif args.command == 'review':
            decide(conn, args.receipt_id, args.state, private_path(args.decision_file).read_text(encoding='utf-8-sig'))
            result = {'receipt_id': args.receipt_id, 'state': args.state, 'canonical_eligible': False}
        else:
            result = {'queue': show_queue(conn), 'canonical_eligible': False}
        print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
