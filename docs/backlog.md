# Research backlog — current checkpoint 2026-12-14

Historical work remains in Git history and dated reports. This is the current queue, superseding earlier progress statements.

## Completed
- PR #1–#5: market/archive observations, retail fit gates and S251 external PDF.
- PR #6–#8: normalized community evidence, full intake (1043 runs/9296 metrics, 1126 discovery rows), 14 reviewed pairs, 64 custom Strata files staged/826 samples, 222 Volta matrix rows, 81 links triaged, seven manually reviewed (six numeric), bounded forecast and three candidate BOMs. None imply verified purchase.
- Step 1: frozen normalized input corpus recovered and locked, full offline replay/regression CI, SQLite schema v1, source review S252–S263; see stabilization documentation.

## P0 — step 2: qualification (in progress)
- Primary ledger covers all 81 priority URLs: 9 numeric-subset, 14 qualitative-subset, 6 blocked, 52 pending. 23 inspected subsets (including 7 prior), not complete source audits. Review 58 blocked/pending links and complete partial extraction; HTTP prefix is not review.
- Eighteen of 64 raw files (356/826 staged requests) bound to explicit configurations; 134 aggregate members verified, 222 metadata-only. All staged requests remain excluded from independent benchmark/ranking counts; finish remaining exact bindings and quality review.
- Cross-source dedup: URL/campaign candidates require experiment identity, not just shared link. Preserve provenance of all representations.
- Selected SAGE/Splash/oMLX v0.8.4 measurements normalized as author-reported descriptive campaigns; finish additional release/cache/SSD data, exact artifacts and quality. No board-power to wall-power conversion; Apple unified memory separate. See stage2 report.
- Resolve Basalt actual context and missing Strata quant; distinguish cached/fresh and allocation/actual/effective context. Review exact Qwen4 artifacts, DFlash/MTP and engine compatibility.

## P0 — hardware, market and own trials
- Inventory existing devices and run baseline tests; build sanitized Russian-language audit tasks, quality/evidence recall, citation accuracy, actual 32/128/256/512/1024Ki, cold/warm/restart, wall energy and TTFT.
- Verify SP3 H12SSL-i / ROMED8-2T, WRX80 and X99 candidate board revisions/lanes/BIOS/PSB/ECC, RAM/SSD, GPU spacing, cooler and full delivered cost. Reconfirm seller history, availability/returns, SMART and PSU independent tests. No verified BOM yet.
- Compare 3060 12GB, 5060 Ti 16GB, 3090, native V100 PCIe 16/32GB and alternate Intel/AMD paths; same artifact/host controls. Measure 64/128/256GiB and channels/STREAM, PCIe width/gen, SSD IO, NUMA, power cap plateau, thermal soak and noise. Circuit validation before load.
- Evaluate SSD weight/PLE/Engram offload separately from persistent KV, write endurance, cold/warm restore, cache correctness and effective context. No production adoption of SAGE or Apple architecture.

## Next roadmap steps
3. Extend adapters (LocalMaxxing, OpenLLMTest, Intel and AMD, licensing/schema gates); resolve remaining optimization links and defensive dataset license/sample review.
4. Build controlled hardware predictor; current grouped median and bounded context interpolation are exploratory, no unseen-GPU extrapolation.
5. Verify market prices and lifecycle cost; 415 historical records, zero verified.
6. Optimize complete BOM under compatibility/energy/budget/expansion hard gates; zero purchase-ready.
7. Own task-level benchmarks, quality and wall joules; compare Nemotron/Nanbeige and other candidates.
8. Staged upgrade planning and resale accounting.
9. Generated UI/dashboard from canonical data, not a second source of truth.

Accepted design constraints unchanged: initial 100k RUB, 850W normal/1000W AC cap, one GPU first, scalable base preferred, 64–128GiB initial / 128–256GiB Tier 2, no purchase approval. ADR 0008 is accepted; ADR 0007 remains proposed except superseded expansion requirement.

Pilot: `scripts/local_lab.py` and `scripts/bom_plan.py` provide a loopback-only synthetic smoke harness and separate planning estimates. See stage2-lab-bom report. Stage 2 remains open.

Lab v2: read-only inventory and bounded telemetry, explicit per-pool memory calculator, native llama.cpp/Ollama synthetic retrieval pilot. Physical runs, AC meter correlation and large-context validation remain pending.

Lab v3 (pilot): local artifact manifests, conservative dense GQA KV accounting and hypothetical per-pool placement, evidence-scoped optimization matrix, exact llama.cpp token-ID workloads, bounded concurrent waves and read-only telemetry, paired experiment planner/evaluator. Physical runs, raw cache and engine version verification, Strata/Basalt live runtime adapters and full predictor calibration remain open.

Prediction v0.5.5: feature ledger and exclusion reasons, group-aware Basalt descriptive baseline and exact-arm Strata context interpolation, conditional resource roofline and offline llama-bench importer. Real physical-host grouping, calibrated uncertainty, multi-GPU traffic traces, hybrid state and own measurements remain blockers.

BOM optimizer v1: curated historical offer combinations, cost bands, single-socket and capacity policy, conditional AC/memory scenarios, planning-only Pareto and replacement/addition estimates. llmfit and GGUF adapters are separate from evidence certification. Physical tests, verified checkout and actual slot/PSU/ECC validation remain required; no new hardware acquisition authorized.

Compatibility v0.5.7: four reference boards, PCIe population and conditional electrical checks, NVLink simulation-only accessory, market aging/duplicate candidates and capacity-target upgrade paths with parts-only budgets. Actual board revisions, cable/connector fit, ECC, AC and runtime measurements remain unresolved. Llama Builds is a discovery/secondary source, not an independent benchmark corpus.

Lifecycle v0.5.8: resale-aware DAG labels retain acquisition lot identity and bundle remainder, with conservative zero/50/70/85% net recovery scenarios. Global cheapest modeled path through any Tier2 state (within existing bounded graph), liquidity simulation with delayed proceeds, optional modeled AC screen. Actual completed-sale history, remaining useful life, operating costs, broader hardware graph and physical measurements still needed.

Multi-GPU v0.5.9: optional expanded graph with H12SSL-i migration and explicit assumed cap profile; ROMED8-2T reference only until a complete priced offer is qualified. Separate nominal and assumed power. nvbandwidth import for later physical qualification. Cash/time joint optimization and actual sales, AC and topology measurements still pending.

## Current priority — Tier 2 first (ADR 0008)
- P0: exactly two GPUs, 24–48GiB initial target aggregate, 128–256GiB RAM, 2–4TB storage; 700W preferred and 850W upper modeled screen; 1000W project ceiling remains separate. Retain X99 and KRPA as possible permanent platforms; H12 expansion not mandatory. Three/four GPU research optional.
- P0: compare same artifact and filled context, fresh prefill/TTFT, sustained decode, quality, placement, actual AC; no assumed GPU performance ranking. Qualify exact source pair reports, then own device tests. Capy Flash thread/ISA/miss-split case reviewed, not independent normalized runs.
- Use tier2_planning.py as primary planning report. Legacy upgrade_graph/lifecycle/multigpu commands preserve historical experiments, not roadmap commitments. Full sale history, price confirmation, physically qualified BOM and joint cost/time optimization remain open.

Tier2 qualification v0.6.1: professional GPU offer extension and 4TB alternative, 225W 3090 sensitivity, explicit per-pair test campaign and offline report validation. No approved hardware or real runs. Same-capacity swaps after Tier2, fresh price checks, exact artifact/runtime binding, genuine 256/512Ki tests and controlled power curves remain open.

Public runtime review: S290–S298, prioritize exact artifact A/B for qwen4_fast vs Strata on one RTX3090; Turing single-device fork and modified 2080 Ti remain experimental; NInfer upstream support must not be conflated with forks. No new normalized runs or hardware decisions.

Market Watch P0: public observation staging and validation available; live authorized Avito access and scheduling must be tested separately. Validate quotes and full delivered BOM before promoting; current optimizer still uses curated historical offer IDs. Seller references and failure evidence stay local; no statistically justified failure rates. H42 H12D-8D+BMC already in hardware registry, watch exact PCB and CPU compatibility, no new verified quote.
