# Active research backlog — Tier 2 first

Checkpoint 2026-12-14, v0.6.4 (baseline v0.6.3). [ADR 0008](../decisions/0008-tier2-first.md) governs; [tiers](../builds/tiers.json) is the machine-readable target. [Research status](research-status.json) is a dated snapshot; Issues are the live execution queue. [Historical backlog](backlog-2026-12-14-v063.md) retains detailed context.

| ID | Priority | Issue | Checkpoint | Completion gate |
|---|---|---|---|---|
| MW-01 | P0 | [#23](https://github.com/dancyuser/local-ai-lab/issues/23) | in_progress | Two real consecutive scans; separate last-seen and event history; coverage, failures, privacy-safe daily PR; verified hourly schedule. |
| MW-02 | P1 | [#24](https://github.com/dancyuser/local-ai-lab/issues/24) | pending | Reproducible exact-SKU aggregates with freshness and sample counts; qualified delivered quotes explicitly promoted to optimizer. |
| EV-01 | P0 | [#25](https://github.com/dancyuser/local-ai-lab/issues/25) | in_progress | Disposition of all 81 URLs and 64 raw files; explicit unresolved cases, provenance, experiment identity and lock replay. |
| RT-01 | P1 | [#26](https://github.com/dancyuser/local-ai-lab/issues/26) | in_progress | Exact artifact/runtime comparisons, separate cache, placement and quality semantics; explicit unsupported cases. |
| LAB-01 | P0 | [#27](https://github.com/dancyuser/local-ai-lab/issues/27) | blocked | Local inventory, circuit review, reproducible own baseline reports with quality and AC coverage; blocked tests explicit. |
| BOM-01 | P0 | [#28](https://github.com/dancyuser/local-ai-lab/issues/28) | in_progress | Complete <=100k pre-purchase candidate or explicit infeasibility, two-GPU path and all hard gates; physical acceptance separate. |
| PRD-01 | P1 | [#29](https://github.com/dancyuser/local-ai-lab/issues/29) | in_progress | Group-held-out calibration and abstention, real energy/resale evidence and joint cost/time model. |
| UI-01 | P2 | [#30](https://github.com/dancyuser/local-ai-lab/issues/30) | pending | Reproducible derived reports from canonical registries/SQLite; no duplicate truth or private data. |

Dependencies gate completion, not the start of independent subtasks. Market, evidence and physical inventory proceed in parallel.

## Roadmap / release gates

| Stage | Proposed release | Exit criterion |
|---|---|---|
| I Architecture | 0.6.4 | Policy/docs aligned; history retained; issue links, evidence and acceptance criteria; policy/regression CI passes. |
| II Market | 0.7.x | MW-01/02 acceptance: real cycles, coverage, freshness, qualified price handoff. |
| III Evidence | 0.8.x | EV-01/RT-01 acceptance: dispositions, comparable evidence, explicit unresolved cases. |
| IV Physical lab | 0.9.x | LAB-01 acceptance: own Tier 0 measurements and safety gates. |
| V Procurement | 1.0 | BOM-01: affordable complete candidate and documented two-GPU path or explicit infeasibility. No purchase approval. |
| VI Tier 1 to 2 | 1.x | Physical acceptance of Tier 1; second GPU only after measured limitation and economics; verify Tier 2 quality, power and stability. |
| VII Reporting/refinement | 2.0 | UI-01/PRD-01 derived reporting and calibrated forecasts; lightweight reports earlier allowed. |

## Baseline evidence

- Locked floors: 1073 runs, 9451 metrics, 1126 discovery rows, 34 pairs, 826 staged requests. Not independent experiment counts.
- 81 priority URLs: 9 numeric subset, 14 qualitative subset, 6 blocked, 52 pending. The 23 inspected subsets are not complete source audits.
- 18/64 raw files bound, 356/826 requests: 134 verified aggregate members, 222 metadata-only. Staged raw requests excluded from independent ranking counts.
- 415 historical market observations; no verified current delivered prices; public event ledger empty; Dot live operation unconfirmed.
- No own physical campaigns or purchase-ready BOM; strict predictor training export empty.

## Closure rules

Link reviewed PRs and evidence; distinguish software implementation from real acquisition, measured performance and physical certification. Record missing/failed/blocked cases. Update checkpoint at releases; live issue state is not inferred from the snapshot. No automatic purchase or merge. Tier 3 optional and outside the critical path.
