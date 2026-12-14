# Community benchmark evidence pipeline

## Scope and reproducibility

Canonical legacy JSON registries remain unchanged. This is a separate append-only observation layer; SQLite and CSV are derived, never the source of truth. Snapshot JSONL files store upstream repository, immutable commit, original path and Git blob SHA, plus allowlisted facts. The full refresh verifies the original Git blob SHA before sanitizing; seed snapshots use the SHA returned by the GitHub connector (not locally recomputed). Historical source revisions are preserved; same source/path/blob deduplicates. Independent submissions remain distinct; a system signature is not a physical machine ID. RigBase is discovery-only to avoid double-counting source observations; source URLs are retained.

At initial intake (2026-12-14): Basalt pinned tree contains 433 JSON files across 11 models, 153 Qwen4. Strata pinned tree contains 149 results.json files across multiple incompatible protocols, plus README-only reports. Initial checked-in sample: 16 Basalt Qwen4 files and 6 Strata reports (4 legacy results and 2 reviewed READMEs). Not a complete checked-in corpus. Full pinned intake has since been executed and verified (see manifest below). Unsupported Strata schema files go to quarantine with path/hash, not fabricated results. Files with missing data stay null. Bulk llm-speed data is summary-only; signature verification and detailed data not implemented. RigBase compilation attribution: RigBase (getrigbase.com), CC BY 4.0; each row retains its original source URL. llm-speed (https://llm-speed.com/data), CC BY 4.0. Basalt and Strata source repository MIT licenses; links are retained; data facts only, no prompt text or raw log redistribution. The remaining catalog entries require source/terms/schema review or manual primary evidence extraction.

## CLI (Python 3.10+, no additional packages)

```sh
python3 scripts/community.py build
python3 scripts/community.py report
python3 -m unittest discover -s tests
python3 scripts/validate.py
# Full pinned import; no source programs are executed, only data is downloaded.
python3 scripts/community.py refresh --source all
python3 scripts/community.py build
python3 scripts/community.py report
# Explicitly advance the two GitHub source revisions; keep old snapshots.
python3 scripts/community.py refresh --source basalt --latest
```

Global options before subcommand: --snapshots PATH, --db PATH, --out PATH. Refresh writes immutable content-addressed snapshots and a manifest with expected/downloaded/failed/quarantined counts. Nonzero exit on failed downloads; review the manifest even on partial success. Never call an incomplete refresh a full corpus. For a refresh outside the repo choose a separate snapshot directory, copy reviewed seed snapshots into it first if historical continuity is needed. GitHub workflow produces a downloadable artifact; no automated push or overwrite to main.

## Data design

benchmark_sources, systems, gpu_devices, memory_configs, model_artifacts, engine_builds, benchmark_runs, benchmark_metrics, benchmark_failures, quarantine, discovery_results, marketplace, market_gpu_links, gpu_aliases, system_boms, legacy_benchmarks. Hardware and market IDs remain in their original registries. Only a small reviewed set of historical GPU-only market scenarios is linked; full BOM rows require separate verified purchase evidence.

Source evidence class A: exact artifact, protocol, raw request data, repetitions, relevant environment and reproducibility review. B: detailed externally reported measurements; C: partial community data; D: claims; E: estimates. No automatic A from JSON alone. All current seeds B/C. D/E are excluded from measured cohort and cost views. A/B/C never imply independent reproduction. Basalt headline decode is the token-weighted aggregate of separate fixtures; individual fixture metrics separate. Basalt 16K/64K are target lengths; actual lengths not inferred. Strata allocated context and actual prompt counts are distinct. Standard Strata per-request truncated responses are preserved separately from successful task results. GPU power limits not wall power. Unknown per-GPU VRAM remains null. For 2/3 Tesla runs machine.gpu only reports primary GPU, so README-derived topology overrides it explicitly. All other multi-card hints require verification.

## Analysis outputs

- observations.csv: separate engine, model, quant, protocol, version, KV, actual context and workload
- gpu_configurations.csv: GPU inventory, CPU, RAM, bandwidth, topology
- cohorts.csv: descriptive within-protocol distributions; null or unmatched fields do not prove comparability
- gpu_price_scenarios.csv: historical asking-price / single-card decode ratio, explicitly NOT full BOM or confirmed stock
- failures.csv, quarantine.csv, missingness.csv, discovery_results.csv
- summary.json: evidence gaps and gates for full-system ROI, energy, task quality, upgrade and context

Use SQLite joins to compare platform cohorts; do not combine different versions, artifact variants, fixtures or cached/fresh prompts in one causal estimate. Use within-rig A/B comparisons first. Only compare task energy when wall joules and task success measured; energy at GPU power limit is not measured energy. Full configuration price requires all BOM components incl. cooling, cables, case, delivery, etc. 850 W AC goal / 1000 W AC ceiling and 100k RUB start are unchanged. No pricing or energy estimate promoted to measurement.

## Extending the source catalog

For unstructured sources, add a reviewed-v1 JSONL row with source registered in sources.json; path + immutable upstream revision/hash (for non-Git sources use original URL and captured content SHA-256), original_url, format, engine/version, model/quant/revision, protocol, date, GPU list, CPU/RAM, context_tokens, evidence_class, status, and metrics as {workload, metric, value, unit, target_tokens, actual_tokens, cache_state}. Unknown fields null. Include failures with workload/status/count. The two checked-in README examples demonstrate the format. Do not execute downloaded shell scripts or copy user prompts/output, login IDs, private paths or credentials. Review source and reuse terms before adding any new automated adapter. No blanket crawler for Reddit or GitHub Discussions.

## Research backlog

P0: full pinned refresh completed; review quarantined files; resolve custom Strata schemas with report-specific metadata; RigBase original-source promotion and deduplication; documented LocalMaxxing GET API pagination and data reuse terms; openllmtest v1.1/v1.2 parser with data license review. P1: b70-bench issue schema, llama.cpp discussions with immutable comment provenance, PolyStrata non-overlap, KTransformers and ik_llama reports. P2: verified full-system BOMs, controlled CPU/RAM/PCIe/power sweeps, task-level quality & wall-joule measurements, causal/forecast models only after holdout validation. Do not treat coverage as complete.

## Verified first full refresh

See [intake manifest](intake-2026-12-14.json) and [GitHub Actions artifact](https://github.com/dancyuser/local-ai-lab/actions/runs/49257891745/artifacts/16736242152). Downloaded all 433 Basalt, 149 Strata, 1126 RigBase and 214 llm-speed rows/files; 64 Strata custom-schema files quarantined. Normalized 734 run records (including 214 llm-speed summaries), 8360 metrics, 277 failure/truncation records and 1126 discovery rows; six reviewed pairs. SQLite integrity and FK checks on the downloaded artifact passed. Artifact expires 2027-03-14; save the archive locally. Full snapshots are not in Git history; checked-in seeds and pinned references are. RigBase and llm-speed live data can change.

Additional generated reports: paired_deltas.csv (reviewed A/B and same-rig observational pairs), long_context.csv, verified_bom_efficiency.csv, energy_efficiency.csv, task_outcomes.csv. Empty reports mean the required evidence is absent, not zero performance. Supply reviewed full BOMs via verified-boms.json and source-backed paired experiment definitions via paired-experiments.json; do not infer upgrades from unmatched rigs.

## Expanded platform review (second pass, 2026-12-14)

[Report](../../docs/community-platform-review-2026-12-14.md) · [Manifest](platform-intake-2026-12-14.json). Run `python3 scripts/platform_cohorts.py` after build/report. It exports complete platform inventory per metric, exact-build single-accelerator Basalt cohorts, hardware variants, actual-context speeds, raw quarantine review status and candidate discovery links. No cross-engine causal claims. Raw staging in `staged_custom_samples.csv` is separate from measured metrics; six recognized request layouts and 542 numeric samples from 50 raw files in the full intake. 14 raw files remain unsupported. All 64 still excluded pending context and topology binding; 9 have related README evidence. Existing S251 PDF metrics now also appear in the common normalized index (107 projected, not new measurements). The second full data ZIP is available via the manifest; keep a local copy before expiry.

## Current authoritative checkpoint — stabilization

The historical statements above about seed-only Git and expiring full input snapshots are superseded: [snapshot-lock.json](snapshot-lock.json) pins all 15 normalized inputs from the third intake. Standard CI and offline build now use the full corpus, no network or Actions artifact required. Schema v1 is checked by snapshot_lock.py; rebuild older DBs. See [step 1](../../docs/data-stabilization-2026-12-14.md) and [current backlog](../../docs/backlog.md). Manual refresh produces candidate data only; new snapshots must be reviewed and explicitly appended to the lock. No changes to ranking or procurement eligibility.
