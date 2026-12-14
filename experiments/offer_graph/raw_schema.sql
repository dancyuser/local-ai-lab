BEGIN IMMEDIATE;

CREATE TABLE raw_artifact (
    content_sha256 TEXT PRIMARY KEY CHECK (length(content_sha256)=64),
    payload BLOB NOT NULL
) STRICT;

CREATE TABLE raw_receipt (
    id INTEGER PRIMARY KEY,
    receipt_sha256 TEXT NOT NULL UNIQUE CHECK (length(receipt_sha256)=64),
    content_sha256 TEXT NOT NULL REFERENCES raw_artifact(content_sha256),
    source_type TEXT NOT NULL CHECK (source_type='authorized_local_file'),
    source_ref TEXT NOT NULL,
    authorization_ref TEXT NOT NULL,
    evidence_type TEXT NOT NULL CHECK (evidence_type IN ('image','export','document','note','unknown')),
    completeness TEXT NOT NULL CHECK (completeness IN ('complete','partial','unknown')),
    freshness TEXT NOT NULL CHECK (freshness IN ('current','historical','unknown')),
    quality TEXT NOT NULL CHECK (quality IN ('direct','derived','unknown')),
    evidence_available_at TEXT,
    evidence_available_at_precision TEXT NOT NULL CHECK (evidence_available_at_precision IN ('instant','date','unknown')),
    observed_at TEXT,
    recorded_at TEXT NOT NULL,
    listing_id TEXT,
    listing_id_evidence TEXT,
    CHECK (observed_at IS NOT NULL OR freshness='unknown'),
    CHECK ((evidence_available_at IS NULL) = (evidence_available_at_precision='unknown')),
    CHECK ((listing_id IS NULL) = (listing_id_evidence IS NULL))
) STRICT;

CREATE TABLE intake_queue (
    receipt_id INTEGER PRIMARY KEY REFERENCES raw_receipt(id),
    state TEXT NOT NULL CHECK (state IN ('pending','reviewed','rejected')),
    enqueued_at TEXT NOT NULL,
    decided_at TEXT,
    decision TEXT,
    CHECK ((state='pending') = (decided_at IS NULL)),
    CHECK ((state='pending') = (decision IS NULL))
) STRICT;

PRAGMA application_id=1330074177;
PRAGMA user_version=1;
COMMIT;
