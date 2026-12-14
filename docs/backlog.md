# Backlog

- P0: identify existing device specifications and execute baseline tests.
- P0: resolve exact Qwen4 files and runtime compatibility on 16, 20, 24 GiB.
- P0: verify the five historical listings and collect comparable prices for GPU, RAM, PSU and NVMe.
- P1: compare Nemotron and Nanbeige with common task harness; measure reasoning tokens and latency.
- P1: index applicable inference optimization entries for Ampere, Turing and Blackwell; preserve upstream references.
- P1: resolve remaining X URLs and Spellbreaker.
- P1: verify hardware support before buying modified CMP or SXM2.
- P2: machine-readable estimates, build BOMs, cost history, and automated validation.
- P2: optional generated dashboard (not a second source of truth).

## 2026-12-12 priorities
- P0: compare Strata DFlash2 vs llama.cpp on the same artifact and prompt set, including Russian and long context; verify actual context, cold/warm cache, acceptance and wall power.
- P0: Magnitude 12/24GiB streaming; measure SSD random read and RAM pressure. Compare DSX 2x3090 and 2xV100 PCIe, including quality with expert deferral off.
- P1: price survey of 12GiB Ampere and V100 PCIe 32GiB; compare power and upgrade loss.
- P1: resolve Q4X/QFNX/Q38X, Spellbreaker, UME, Pixel-LLM and remaining X IDs.
- P1: defensive dataset sample review and license gate; no full download yet.

## Endgame-first P0
- Compare SP3 H12SSL-i / ROMED8-2T, WRX80, dual X99 and alternatives on used-market prices, BIOS, electrical lane maps, GPU spacing, DIMM QVL, storage sharing, idle/loaded host power and full staged BOM. Quantify stranded cost and achievable endgame within cap.

## Plateau-first P0
- Measure available circuit and host cooling budget; select low-power single-socket platform and verify stock/reset PSU envelope. Run paired prefill/decode/task benchmarks on 3090, 5060Ti and mixed pairs; test third GPU as helper or separate service. Compare professional 24/32GB cards by actual performance, resale and used price. Validate thermal soak and noise.

## Long context P0
- Local tokenizer corpus inventory; benchmark sanitized Russian multi-document audit tasks at 256/512/1024Ki and smaller controls. Compare full-context, retrieval plus long context and exhaustive evidence ledger; validate memory and power plateau at actual fill. Test Strata/llama.cpp Qwen4 and host RAM KV prototypes.

## Avito procurement P0
- Track queries in avito-watchlist.json; verify PSB, board revision/lane map, RAM channel population, GPU health, SSD SMART, complete delivered cost and power/thermal qualification. No 1–2TiB RAM requirement; benchmark 128 vs 256GiB before expansion.

## Qwen4 GPU comparison 2026-12-14
- P0: reproduce 32K speed and actual 128/256/512/1024Ki filled results separately with 3060 12GB; compare 64/128GiB host and Gen3 vs Gen4. Record same artifact, draft/KV, quality, wall power, peak memory and I/O.
- P1: native V100 16GB qualification (SKU, cooling, power, legacy CUDA); RTX3080 10GB / 5060 8GB alternatives; RTX5060Ti Basalt conditional test against 3090, llama.cpp and Strata. See [external report](gpu-tier-list-qwen4-2026-12-14.md); author tier not production readiness.

## Community benchmark pipeline — 2026-12-14
- Implemented: independent append-only evidence layer, four source adapters, reviewed manual intake, normalized DB, CSV outputs, conservative source-level dedup and price-scenario linkage. See [implementation and gates](../benchmarks/community/README.md).
- P0: complete bulk refresh and review manifest; curate unsupported sources, resolve artifact identities, topology and source duplicates. Test CPU/RAM/PCIe matched cohorts, not uncontrolled headline speeds.
- P1: verified full BOM and wall energy/task outcomes before ROI or energy rankings; no automatic changes to ADRs.

## Community platform review — second pass
- Completed: 14 reviewed reports, 107 legacy metric projections, 14 total pairs, exact-build Basalt cohorts, 81 candidate primary links and six custom Strata numeric staging layouts. Full original corpus reverified; Strata pinned refresh 149/149; 8,605 metric rows and 542 staged samples. See [review](community-platform-review-2026-12-14.md).
- P0: bind metadata and deduplicate 50 staged Strata files against source READMEs (9/64 raw files have related README review); parse remaining 14; qualify 81 original links by exact artifact/runtime/hardware.
- P0: staged full BOMs with verified listings, ECC and PCIe lane maps; same-artifact RAM/PCIe and actual context sweeps. No change to accepted architecture decisions. P1: license/schema gates for other automated sources and independently reproducible useful-task/energy measurements.
