# Market Watch scan ledger — MW-01 offline contract

Status: software pilot; no real Avito scan, schedule, or daily publishing confirmed. This layer accepts already normalized observations from an external permitted collector (e.g. Dot). Do not commit local archives, private seller data, descriptions, screenshots or account identifiers (including hashes).

## Local archive v1

Store one JSON object per completed/failed cycle in a directory outside the repository. Keep files immutable and replay from genesis; do not mix the canonical material-event ledger into the archive. A cycle has exactly five fields:

- `schema`: integer 1.
- `started_at`, `finished_at`: timezone-aware timestamps, start strictly earlier than finish; nonoverlapping cycles.
- `coverage`: one record per current policy target, exactly `target`, `status`, `normalized_rows`. Status: complete, partial, captcha, blocked, error, not_run. Complete means the collector completed its declared search scope, not exhaustive market coverage. Not_run requires zero rows; other failures may retain already validated positive observations. Count only retained normalized rows, not search result totals or duplicates. Record collector-side raw counts, query filters and page limits separately, locally.
- `observations`: strict market_watch v1 rows; at most one per listing ID per cycle across all targets. Assign overlapping query hits a consistent canonical target before export; do not fabricate removals from omissions. Observation timestamp must be within cycle.

All current 35 targets must be represented, including not_run. A future watchlist change needs explicit schema/policy versioning before mixing archives. No free-text coverage or seller fields. Source access failures must not be silently converted to complete/empty scans.

## Offline commands

```sh
python3 scripts/market_scan.py validate --archive /local/market/cycles --as-of 2026-12-16T00:00:00Z
python3 scripts/market_scan.py daily --archive /local/market/cycles --as-of 2026-12-16T00:00:00Z --day 2026-12-15 --out /local/market/reports/2026-12-15.json
```

UTC day membership follows cycle finish. Daily export requires a closed UTC day. Replay deduplicates exact normalized retries, rejects overlapping conflicting cycles and nonmonotone listing observations. Material events and latest actual observation timestamps remain separate; unchanged prices refresh last-seen, failed/omitted listings do not. Local replay reconstructs events without changing the public event ledger or optimizer. Fresh-listed count means recently observed listed state, not confirmed availability. Daily report contains only controlled target IDs, status counts, event counts and fresh-listed counts; no listing URLs or IDs. Zero cycles means missing evidence, not an empty market.

Exact export retries are idempotent; differing content is refused instead of overwriting. Use a new output path and review amendments if late archive data arrives. Single writer expected; collector must finalize cycle files atomically before replay. This pilot does not implement persistent database, scheduler, collector, price distributions, policy migration or GitHub publisher. Review reports before creating a daily Draft PR; no automatic merge or notification. Synthetic fixtures remain in tests only. Real two-cycle acceptance and privacy-safe publication remain open under #23; price statistics and BOM promotion under #24.

## Acceptance evidence still required

Two consecutive real hourly cycles, actual query/region/page coverage, failure and manual CAPTCHA handling, replay validation and daily export from actual data, separate confirmation of local schedule, and review of the resulting Draft PR. No bypass or purchase authorization.
