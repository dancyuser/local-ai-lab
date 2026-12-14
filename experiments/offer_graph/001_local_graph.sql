BEGIN;
CREATE TABLE workspace (singleton INTEGER PRIMARY KEY CHECK (singleton=1), dataset TEXT NOT NULL CHECK (dataset IN ('fixture','real')), policy_hash TEXT NOT NULL) STRICT;
CREATE TABLE listing (id TEXT PRIMARY KEY, seller_key TEXT) STRICT;
CREATE TABLE listing_snapshot (
    id INTEGER PRIMARY KEY, listing_id TEXT NOT NULL REFERENCES listing(id), content_hash TEXT NOT NULL,
    raw_json TEXT NOT NULL CHECK (json_valid(raw_json)), UNIQUE(listing_id,content_hash), UNIQUE(id,listing_id)
) STRICT;
CREATE TABLE scan_cycle (
    id TEXT PRIMARY KEY, raw_digest TEXT NOT NULL, started_at TEXT NOT NULL UNIQUE,
    envelope TEXT NOT NULL CHECK (json_valid(envelope)), recorded_at TEXT NOT NULL,
    projection_version TEXT NOT NULL CHECK (length(projection_version)=64)
) STRICT;
CREATE TABLE offer_observation (
    cycle_id TEXT NOT NULL REFERENCES scan_cycle(id), listing_id TEXT NOT NULL REFERENCES listing(id),
    snapshot_id INTEGER NOT NULL, observed_at TEXT NOT NULL, target TEXT NOT NULL, verified INTEGER NOT NULL CHECK (verified IN (0,1)),
    stock_quantity INTEGER CHECK (stock_quantity >= 0), projection TEXT NOT NULL,
    PRIMARY KEY(cycle_id,listing_id), FOREIGN KEY(snapshot_id,listing_id) REFERENCES listing_snapshot(id,listing_id)
) STRICT;
CREATE TABLE normalization (
    snapshot_id INTEGER NOT NULL REFERENCES listing_snapshot(id), version TEXT NOT NULL, normalized_at TEXT NOT NULL,
    clean_json TEXT NOT NULL CHECK (json_valid(clean_json)), state TEXT NOT NULL CHECK (state IN ('explicit','review')),
    PRIMARY KEY(snapshot_id,version)
) STRICT;
CREATE TABLE offer_variant (
    id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL, version TEXT NOT NULL, ordinal INTEGER NOT NULL,
    stable_key TEXT, parse_state TEXT NOT NULL CHECK (parse_state IN ('explicit','review')),
    evidence TEXT NOT NULL CHECK (json_valid(evidence)), alternative TEXT CHECK (alternative IS NULL OR json_valid(alternative)),
    CHECK ((stable_key IS NULL) = (parse_state='review')),
    UNIQUE(snapshot_id,version,ordinal), UNIQUE(id,snapshot_id,version),
    FOREIGN KEY(snapshot_id,version) REFERENCES normalization(snapshot_id,version)
) STRICT;
CREATE INDEX variant_history ON offer_variant(stable_key,version);
CREATE TABLE offer_component (
    variant_id INTEGER NOT NULL REFERENCES offer_variant(id), ordinal INTEGER NOT NULL,
    sku TEXT NOT NULL, role TEXT NOT NULL, quantity INTEGER NOT NULL CHECK (quantity>0), condition TEXT NOT NULL,
    evidence TEXT NOT NULL CHECK (json_valid(evidence)), PRIMARY KEY(variant_id,ordinal)
) STRICT;
CREATE TABLE offer_price (
    id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL, version TEXT NOT NULL, variant_id INTEGER,
    kind TEXT NOT NULL, low_kopeks INTEGER, high_kopeks INTEGER, unit TEXT NOT NULL, minimum_quantity INTEGER,
    delivery TEXT NOT NULL, eligibility TEXT, currency TEXT NOT NULL CHECK (currency='RUB'), evidence TEXT NOT NULL CHECK (json_valid(evidence)),
    CHECK ((variant_id IS NULL) = (kind='headline')), FOREIGN KEY(snapshot_id,version) REFERENCES normalization(snapshot_id,version),
    FOREIGN KEY(variant_id,snapshot_id,version) REFERENCES offer_variant(id,snapshot_id,version)
) STRICT;
CREATE TABLE review_queue (
    snapshot_id INTEGER NOT NULL, version TEXT NOT NULL, queued_at TEXT NOT NULL, reason TEXT NOT NULL,
    resolved_at TEXT, PRIMARY KEY(snapshot_id,version), FOREIGN KEY(snapshot_id,version) REFERENCES normalization(snapshot_id,version)
) STRICT;
CREATE TABLE listing_cohort (
    listing_id TEXT NOT NULL REFERENCES listing(id), cohort TEXT NOT NULL, comparison_key TEXT NOT NULL, PRIMARY KEY(listing_id,cohort)
) STRICT;
CREATE TABLE report (
    digest TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('daily','statistics')), generated_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('fixture_only','local_review_required')), PRIMARY KEY(digest,kind)
) STRICT;
PRAGMA application_id=1330074178;
PRAGMA user_version=1;
COMMIT;
