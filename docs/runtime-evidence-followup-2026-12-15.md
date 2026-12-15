# Runtime evidence follow-up — 2026-12-15

Follow-up to [initial intake](runtime-evidence-2026-12-15.md). Primary-source review only; no execution, new independent benchmarks, prices or hardware procurement. IDs S-RT-20261215-01..08 in sources/registry.json. Preserve older notes and corpus; this follow-up refines them where source claims conflict.

## 1. Mixed GPU residency: existing evidence, not a new experiment

S-RT-20261215-02, measured Dec 6. Exact README blob equals the one already reviewed in raw-bindings-stage2.json (five single-request arms). The latest upstream revision therefore adds no independent run. Host Ryzen 5 4500 / 47.9GB reported RAM, RTX 5060 Ti 16GB + RTX 3080 10GB, custom local CUDA 13.5 build. Q4_K_M derivative, not the canonical base; external 14.1GB table mmap; original MTP block not used.

Selected author results:

| Configuration | Actual prompt | Configured window | Decode tok/s | Resident experts |
|---|---:|---:|---:|---:|
| two GPUs, trunk split | 3937 | 8192 | 173.91 | 10240 |
| two GPUs, KV streamed | 3937 | 131072 | 39.39 | 9951 |

The second row is NOT an actually filled 131K benchmark. The drop is 77.35% between these two settings, not a controlled context-length effect. Different memory allocation/cache, single request per arm, informal quality only; no wall power. The single-3080 mmap baseline is also a different prompt and topology, hence the dramatic ratio is not a controlled GPU scaling factor. No transfer to a 3060+3090 or X99 host.

Research consequence: benchmark residency and prefill separately before buying a second GPU. Separate PLE reads from expert reads and KV traffic; measure loaded PCIe link, per-device VRAM and cache misses; compare same artifact and actual input length, including one-card and two-card arms. A memory footprint reduction must not be reported as equivalent task quality.

## 2. New counterexample: MTP update on RX6800

S-RT-20261215-01, measured Dec 8, issue published Dec 10. Ryzen 5700X, dual-channel 64GB DDR4-3600, RX6800 16GB, Linux/HIP, Strata q4-lite source e654c31, version 0.1.75.0. UD-IQ4_XS two-shard artifact, converted trunk and embedded MTP, RAM PLE and pinned host expert arena 16.25GiB. 5558/10240 resident expert pairs.

Author reports actual fresh input of 128308 tokens, 1030.7 prefill and 78.2 decode tok/s, two synthetic needles correct; one run per cell, nine cells, engine-side timings, no independent verification. The entire context ladder is not nine independent physical hosts. At fixed spec=4/min-p=.5, old draft decode 81.4/84.4 and new 71.9/86.8/84.7: medians 82.9 and 84.7, +2.17%, overlapping ranges. Mean accepted length reported 1.38 vs 1.10; lower min-p changed another variable. The source author considers the update not beneficial. Neither improvement nor regression is statistically established. GPU hwmon mean 164–165W, not system AC; cap 219 to 201W did not alter load or speed. This is a useful counterexample to assuming newer draft or lower configured cap implies benefit.

Retain qualitative source classification until exact experiment identity, model/draft manifest, raw per-request evidence, output counts and duplicate campaign review are complete. No promotion to numeric normalized corpus. AMD remains alternative research branch; no change to CUDA-first baseline.

## 3. SoloSpec integration is not ready for procurement assumptions

S-RT-20261215-04..06,08, pinned aa145d6dd803230bbb76cb178a88358a56f60d4c. Published Qwen3.8-27B two-pass route targets GB200 Linux arm64/NVFP4. Target revision 482ca0f3832238542f8f5295dde86b5f22711d80; adapter/head 2e1c77c5e46b2553cb15bafde6ea8a33852eb879. Separate model-specific integrations exist for DiffusionGemma and Nemotron Lightning; no supported generic Qwen4 GGUF route established. One-pass Qwen code exists but the checkpoint is explicitly pending. The GB300 Fibonacci demo emits different numbers of output tokens (87 vs 118) and measures end-to-end streaming including prefill; its ratio is not pure decode or matched completed-task throughput.

Important for audit workload: current Qwen and DiffusionGemma speculative endpoints reject constrained output grammars, including JSON schema and tool choices that require a grammar, plus active token bias/penalties and minimum length. A sampling comparison must account for filter semantics and RNG behavior, not require identical sampled output from the same seed. Use AR fallback for unsupported controls; do not silently disable schema constraints. Licensing is split between NVIDIA-original MIT code, upstream patches and adapter weights.

Disposition: research-only. First demonstrate the exact supported target/adapter/backend and task behavior. Until then do not assign speedups to 3090, 5060Ti, V100, X99 or budget BOM. Do not run unreviewed installers.

## 4. DeepSeek 1214: documentation inconsistency and quality tradeoff

S-RT-20261215-07, guide last updated Dec 14. All disk sizes are vendor decimal GB. The earlier intake cited introductory estimates (80/86GB for two-bit); the artifact-specific table instead estimates ~92GB for both. The same guide states ~64GB for IQ1_S in its table, but ~128GB in its local run section. Treat these as inconsistent vendor estimates, not established minima; use 128GB combined as a conservative initial *test planning* reference for IQ1_S, with separate per-pool accounting and actual runtime telemetry. No guarantee of launch, no change to RAM purchase gate.

Selected 1214 artifact comparisons (vendor KLD, smaller is closer to reference; not task success):
- UD-IQ1_S: 233.0GB download, 110.6GB Engram, 122.4GB other weights; multilingual KLD .3928, long-context KLD .2477.
- UD-IQ1_M: 250.4GB download; multilingual .2572, long-context .1522.
- UD-IQ2_XXS: 300.5GB, 135.2GB Engram; multilingual .1584, long-context .0839.
- UD-Q2_K_XL: 334.8GB, same reported Engram format and size; multilingual .0899, long-context .0487.

For the Russian-language audit use case, quant selection must explicitly test multilingual evidence recall and exact citations. Relative KLD reduction from IQ1_S to Q2_K_XL is ~77% multilingual and ~80% long-context in this author protocol, not a corresponding quality increase. Disk overhead +101.8GB. Do not confuse 1017 and 1214, KLD and top-1 agreement, or results on short token chunks with validated 1Mi task performance. The source's introductory and later methodology counts also differ (12 areas vs 10 areas in the equal-weight average); retain per-task KLD and do not combine averages. Full hashes, actual runtime revision and per-pool residency remain unverified.

Storage screen: IQ1_S + Q2_K_XL total 567.8GB if both full artifacts retained; all four above total 1118.7GB before OS, other models, logs or cache. Existing 1TB initial SSD cannot retain all four simultaneously; 2TB candidate has room by arithmetic alone, not a guarantee of usable disk. Dedicated Engram table may be shared only if exact byte identity and runtime support are verified; no assumed dedup. Mainline llama.cpp cannot directly load the lossless MXFP8 table according to the guide; alternative table or Unsloth fork needed. Separate persistent KV writes from weight/Engram reads; do not infer endurance from file size alone.

## 5. QUASAR and GSQ-RCO

Direct QUASAR base card, raw README and model API retrieval all unavailable; public index indicates the repository exists but does not verify artifact sizes or task scores. Retain initial screenshot claims as unverified. Do not substitute Swift fine-tune for base quant or mix it with ISTA weights.

S-RT-20261215-03: upstream SETTINGS documents GSQ-RCO on NVIDIA/AMD at engine >=0.1.76, opt-in; Mac/Intel Arc route hidden. Embedded draft reported 576MiB and external Q8_0 PLE shard. This is specific to the stated artifact/runtime route, not general GPU support. For Qwen main KV only, existing context/profiles.json gives int8 2.578GiB at 256Ki and 5.156GiB at 512Ki per independent full allocation; not GDN/QSA, draft or workspace. A 16GB card remains conditional, especially at 512Ki. Record total RAM and VRAM separately.

## 6. Execution order and acceptance gates

Use existing lab_v3, controlled_experiments, benchmark_campaign and artifact inspection, not a new harness. Priorities are research proposals, not purchase decisions.

1. P0: Qwen baseline on available Tier0 hardware, exact model pack and version; 4K then 32/128Ki where safe, no-draft vs MTP, matched prompts/limits, at least three repeats, quality and memory/AC telemetry. Escalate to 256/512Ki only if feasible.
2. P0: same-host draft update test (old/new), hold sampler and spec fixed before tuning; capture accepted length, verified output count, correct citations and finish reason. Separate custom vs official builds.
3. P0: paired PLE/weight-residency tests, first small Qwen, then DeepSeek IQ1_M vs Q2_K_XL if disk/host allow. Log cold and warm runs, SSD read latency/bytes, cache, actual context and quality. Do not load large artifacts on unqualified hosts.
4. P1: two-GPU placement once hardware exists; use existing mixed 5060Ti+3080 experiment as a reproduction target, not an acquisition recommendation.
5. P1: SoloSpec support and schema/grammar fallback; physical GPU A/B only after matching target/adapter exists.
6. P1: QUASAR primary manifest and raw quality review when access restored.

PR #36 remains research-only. No new benchmarks in locked corpus, model price changes, infrastructure, or hardware approval. Sources reviewed Dec 15; vendor page and issue are mutable, GitHub documentation pinned where possible.
