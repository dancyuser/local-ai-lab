# MW-02 — descriptive market statistics (offline pilot)

Depends on the local cycle contract in [MW-01](market-scan-ledger.md). No new real observations or verified offers. This is a local analysis report, not an optimizer input or public publication contract.

```sh
python3 scripts/market_statistics.py --archive /local/market/cycles --as-of 2026-12-16T00:00:00Z --out /local/market/reports/stats-2026-12-16.json
```

- Replay completed cycles; one latest observation per listing ID, independently of number of scans. Freshness comes from actual observation timestamp, including unchanged price. Stale, ambiguous, defective, modified, unknown price/bundle, hard-risk or not-listed observations are excluded with nonexclusive reason counts.
- Group by exact operator-normalized SKU, target, region, condition and quantity. Unit prices are converted to comparable lot asking totals. Delivery/extras are not assumed zero. A complete delivered total is still an asking-cost estimate, not a verified checkout.
- Report distinct listing counts, P10/25/50/75/90 (linear interpolation, type 7), known delivered totals and unknown count, flags, first-to-last observation span (hours). Suppress percentiles for n below the policy minimum (currently 5), independently for each distribution. This threshold is a heuristic, not a statistical confidence interval.
- Compare current snapshot against snapshots 7/14/30 days earlier using the same freshness window (currently 7 days). Use only cycles completed at or before each cutoff. Cross-sectional median changes may reflect composition; matched-listing percentage changes are separate, only same-cohort listing IDs at both cutoffs. Historical-only cohorts are retained. No extrapolation or assumption of sale from disappearance.
- Include per-target recent scan coverage counts, partial/CAPTCHA/error states, and policy fingerprint. Coverage counts reflect the local archive, not the entire market. Retained positive observations from partial cycles are eligible if other gates pass; representativeness is not established. A listing ID is not a unique physical device or independent seller. Relisting/cross-seller duplicates remain unresolved.
- Export contains no listing URLs/IDs or seller fields. Normalized SKU keys still require human review before sharing. No automatic publishing, no public seller identifiers, no raw text. Use the immutable output writer; identical retries are safe. All report rows remain planning-only, purchase_ready=false and optimizer_promotion=false.

## Remaining work

Real archive and schedule acceptance (MW-01); query-scope evidence and watchlist version migration; cross-listing identity assessment; retail observations with explicit source/date/availability; verified delivered quotes and manual promotion into existing curated optimizer inputs. Realized sale and failure statistics require separately evidenced transactions, not inference from asking prices. No alerts are sent.
