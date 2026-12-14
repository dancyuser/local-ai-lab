# Roadmap step 1 — durable evidence and reproducibility

The qualified intake archive 16741085634 (SHA-256 in snapshot-lock.json) was recovered by a one-time branch workflow 49286500274. Only seven normalized public-evidence JSONL files were added to the eight existing seeds; the original ZIP, raw logs, prompts, marketplace screenshots, generated CSV and SQLite are not committed. All fifteen exact snapshot files and their SHA-256 and row counts are recorded in the lock; historical Strata representations intentionally retained, dedup performed by existing build. No new measurements in this maintenance pass. Data attribution and upstream license caveats remain in the source catalog. No additional raw-source redistribution.

## Rebuild
```sh
python3 scripts/snapshot_lock.py
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
python3 scripts/community.py build
python3 scripts/snapshot_lock.py --db out/community.sqlite
python3 scripts/community.py report
python3 scripts/platform_cohorts.py
python3 scripts/qualification.py
```

SQLite schema version 1 is recorded in PRAGMA user_version. The prior unversioned DB should be rebuilt, not migrated in place; SQLite is derived. Schema changes require version and lock-contract update, tests and documented rebuild/migration. Lock checks path, hash, row count, registered source and provenance, and refuses missing/unlocked files. Database checks version, integrity, FK and coverage floors. A new snapshot requires explicit lock append, source review, no rewriting old evidence, and updated checkpoint floors if appropriate. CI uses the entire pinned corpus offline; manual network refresh is separate, not automatically canonical, and requires review before inclusion. Current minima are floors, not proof of semantic correctness or independent experiments.

Regression tests include tamper/missing/unknown source/duplicate/traversal/unknown version/unlocked/count failures, replay equivalence and DB coverage regression. The full corpus is recoverable from Git even after Actions artifacts expire. Generated outputs can be regenerated; retain original run ZIP separately if exact historical CSV bytes are required. Old probe results need the archived network observations, not assumed reproducible offline. Only the recovery branch had temporary write permission; recovery workflow removed before merge. Main CI remains contents: read.

Remaining risks: upstream licensing for new data, confidence and duplicate campaigns, historical public source URLs, exact artifact identities, no physical reproducibility, branch protection requires repository administration not exposed by connector. No purchase or architecture decision.
