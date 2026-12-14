# Platform cohort review — 2026-12-14

## Reproducible intake

Base: the immutable first intake (artifact 16736242152), all four source snapshot SHA-256 values verified before rebuild. Re-fetched pinned Strata commit 68d642db54d4e41054f74ff09d9d173dbcaa446d, 149/149 files, no transport failures. Other bulk sources were not refreshed, so their dates are unchanged. Full result: [Actions run 49261619040](https://github.com/dancyuser/local-ai-lab/actions/runs/49261619040), [ZIP artifact 16738592023](https://github.com/dancyuser/local-ai-lab/actions/runs/49261619040/artifacts/16738592023), expires 2027-03-14. Independently verified downloaded ZIP SHA-256 and SQLite integrity/FKs. See [manifest](platform-intake-2026-12-14.json).

| Measure | First intake | Expanded |
|---|---:|---:|
| Source catalog | 30 | 31 |
| Normalized run records | 734 | 802 |
| Metric rows | 8360 | 8605 |
| Actual-context >=32768 eligible speed/latency metrics | 2 | 108 |
| Reviewed paired comparisons | 6 | 14 |
| Raw Strata files outside ranking | 64 | 64 |
| Raw files with numeric extraction | 0 | 50 |
| Numeric request samples in staging | 0 | 542 |
| Raw files still unsupported | 64 | 14 |
| Raw files with a related reviewed README | — | 9 |
| Discovery rows | 1126 | 1126 |
| Candidate primary source links | — | 81 |

+138 new numeric metrics from 14 reviewed reports, +107 existing S251 metrics projected to 54 analytical run records. The latter are not new independent measurements. 132 historical benchmark records and 415 market records remain intact. 214 llm-speed entries remain summary-only. All hardware/price/energy conclusions are bounded by source coverage.

## Exact-build Basalt observations

Same Qwen4-35B-A3B, NVFP4, INT8 KV, community-1 preset, engine 0.7.3 commit fc721dec25, configured context 66,661, one accelerator. 26 reports; table below includes 21 desktop discrete GPU reports (excludes 3 laptop and 2 GB10 entries). Actual filled context for these fixture runs is not reported. Artifact content hash, draft settings, clocks, drivers and host hardware not held constant; descriptive cohort, not isolated GPU comparison.

| GPU | Reports | Conversational median t/s | Prose median t/s | Prose min–max | Structured median t/s |
|---|---:|---:|---:|---:|---:|
| RTX 5060 8 GB | 1 | 89.6 | 82.0 | 82.0 | 231.9 |
| RTX 5060 Ti 16 GB | 3 | 188.1 | 146.2 | 143.9–160.4 | 406.9 |
| RTX 5070 Ti 16 GB | 6 | 283.5 | 229.7 | 176.3–284.0 | 697.5 |
| RTX 5080 16 GB | 6 | 332.8 | 280.0 | 225.6–386.7 | 780.2 |
| RTX 5090 32 GB | 4 | 520.2 | 427.3 | 316.0–505.8 | 1218.0 |
| RTX PRO 4000 Blackwell SFF 24 GB | 1 | 185.0 | 165.1 | 165.1 | 405.6 |

Source: [pinned Basalt Qwen4 results](https://github.com/jesdga95/basalt/tree/d32cac97a3cb7e4759e98b30bd46b7a18ecba539/docs/community/runs/qwen4-35b-a3b), regenerated `basalt_exact_build_cohorts.csv`. The PRO 4000 SFF report uses a 70 W GPU cap, not measured power. It is a candidate for follow-up, not a verified energy-efficiency winner. RTX 5060 Ti's structured fixture speed is 2.78× its prose speed; benchmark mix matters. RTX 5070 Ti's 1.61× within-cohort prose range (176.3–284.0) shows why host/platform and runtime must be recorded. The 5060 Ti observations used Gen4/5 x8, not Gen3 x8; extrapolation to X99 is unjustified.

## Source-backed candidate platforms

| Report | CPU / platform | RAM (reported) | GPU / link | Actual prompt | Decode t/s | Prefill t/s |
|---|---|---:|---|---:|---:|---:|
| [2x RTX 3060](https://github.com/Niko1221/Strata/blob/68d642db54d4e41054f74ff09d9d173dbcaa446d/docs/bench-results/2026-10-04-community-2x-rtx3060/README.md) | 2x E5-2678 v3, modified Huanan Gold DDR3 | 121.5 GiB | 2x12 GB, Gen3 x16 each | 98,599 | 40.0 | 1323.3 |
| [2x MI50](https://github.com/Niko1221/Strata/blob/68d642db54d4e41054f74ff09d9d173dbcaa446d/docs/bench-results/2026-10-03-community-2x-mi50/README.md) | E5-2666 v3 | 31.2 GiB | 2x16 GB, Gen3 x16, 85 W cap each | 128,000 | 45.7 | 516.8 |
| [V100 32 GB](https://github.com/Niko1221/Strata/blob/68d642db54d4e41054f74ff09d9d173dbcaa446d/docs/bench-results/2026-10-04-community-v100-16gb-ram/README.md) | i7-13700KF | 15 GiB | native PCIe 32 GB, Gen3 x4, 250 W cap | 128,000 | 67.1 | 1394 |
| [2x P100](https://github.com/Niko1221/Strata/blob/68d642db54d4e41054f74ff09d9d173dbcaa446d/docs/bench-results/2026-10-06-community-2x-p100/README.md) | E5-2699 v4 | 125.67 GiB | 2x16 GB, Gen3 x16, 250 W cap each | 127,736 | 31.2 | 531.4 |
| [2x modified RTX 3080 20 GB](https://github.com/Niko1221/Strata/blob/68d642db54d4e41054f74ff09d9d173dbcaa446d/docs/bench-results/2026-10-08-community-2x-rtx3080-20gb-ud-q4-k-xl-512k-pool/README.md) | single E5-2696 v4, MACHINIST X99-MR9A PRO MAX | 90 GiB LXC, 128 GB installed | 2x20 GB, Gen3 x16, 220 W cap each | 103,999 | 86.3 | 2996 |

Different model/quant/engine versions; cannot rank the GPUs from this table. The two MI50 and V100 reports use Coder IQ1_M, but different hosts/builds. 2x3060 and P100 use GSQ-RCO IQ3_S. Modified 3080 pair uses a fork-specific UD-Q4_K_XL 103.7 GiB artifact and 524,288 shared KV pool for two 262,144 lanes; 104K prompt TTFT 35.1s. It is a useful existence proof for single-socket X99, not validation of generic boards, mods or current upstream binaries. The 2x3060 report has 68.68 GiB sampled peak used RAM and a modified DDR3 dual-socket board; neither 64 GiB sufficiency nor DDR4 X99 equivalence follows. MI50 has all experts in VRAM; current official ROCm gfx906 support is not established by a patched community image. P100/P40 and V100 use experimental legacy builds. The V100 report demonstrates a specific large-VRAM low-host-memory arrangement, not a generic requirement relaxation.

## Speculative decoding and concurrency

[OpenLLMTest v1.2 pinned reports](https://github.com/openllmtest/llm-community-benchmarks/tree/4248060a1398e8e8fa91f77c5c53ddd45ed748e4/benchmarks/inference-speed/qwen4-35b-a3b/results): same RTX5090 / i9-9960X / 128 GB / Gen3 x16, Basalt v0.7.1, exact artifact revision, 120,496 actual input tokens, 240,000 allocated, 400 outputs, three repetitions. Client usage-based rates: off 271.18, MTP 425.169 (+56.78%), DFlash2 376.427 (+38.81%). This is one host; draft window/mode jointly vary. At 491,520 allocation the same 120,496-token MTP prompt measured 442.16; 255,321-token different prompt 477.18. Never interpret this as a causal speedup from longer context. Native and client rates are stored separately.

[Ninabot Sàrl, CC BY 4.0](https://github.com/ninabot-ch/intel-arc-pro-benchmarks/blob/19a2a3e98a9374e6db7dc488e5c6e6e0cd2ffe92/tensor-parallel-27b.md): 4x B60, X299 i9-9980XE, PCIe Gen3 x8 each, 64 GB RAM, local patched vLLM XPU 0.32, Qwen3.8-27B INT4, allocated 131,072. Synthetic single-run concurrency aggregate:

| Streams | No MTP | MTP2 | Delta |
|---:|---:|---:|---:|
| 1 | 59 | 93 | +57.6% |
| 16 | 396 | 404 | +2.0% |
| 32 | 563 | 480 | -14.7% |
| 64 | 685 | 488 | -28.8% |

Cold ~110K reading ~154s INT4; one-worker-per-card patch required to avoid host-RAM pressure. Source is a shared host with other workloads and non-default isolation options; do not deploy with weakened security defaults on sensitive production/audit systems. This is evidence for investigating scheduling by concurrency, not adopting this exact configuration. Intel B65 report uses six local SYCL patches at 8K and five short synthetic tasks; B70 quick result is only Llama2-7B Q4_0 Vulkan pp512/tg128, no SYCL comparative or large-model inference evidence.

## Procurement implications

- Keep 1x RTX3060 12 GB on a single-socket platform as baseline. Historical AV-241/260 asking prices 26.5–34k RUB are unverified; very cheap AV-225/226 likewise. No price eligibility promotion.
- P1 qualification: native V100 PCIe 32 GB, separate from 16GB or SXM adapter; locate a real tested offer (none verified in current data). Compare with 3060, same artifact and actual filled prompts; legacy runtime, power/cooling risk. P1 experiment: 2x MI50 only with support and cooling validation. P100/P40 remain legacy experiments.
- One-socket X99 can support selected 100GB-class MoE configurations; do not assume that every inexpensive X99 board has identical electrical lane mapping or ECC capability. The 2x3080 20GB report is fork/mod-specific. Validate PCIe lane allocation, RAM channel population, cooling, board BIOS and PSU. No move to dual socket from these results.
- Intel Arc B60 24 GB / B65 32 GB remain secondary qualification candidates. Historic AV-383/384 B60 110–119.99k, AV-385 B65 154k on order, AV-382/386 B70 199.94–222.26k; no verified stock. At these asks a card alone exceeds 100k initial total budget. Focus on price tracking and software validation, not immediate purchase.
- RTX5060Ti retail RT-013/002 historical 121.27–125k; cannot fit current total start budget. RTX PRO 4000 SFF report motivates a power-capped test on later upgrade tier; no confirmed price. No new shopping or purchase approval.
- Do not change accepted ADRs until a same-artifact test measures 64 vs 128GiB and Gen3 vs Gen4 where technically possible, actual 32/128/256/512/1024Ki context, useful task success, wall joules, stability, noise, and total delivered BOM.

## What remains

Five major acquisition source adapters remain the same four live adapters plus the existing legacy PDF projection; B70, OpenLLMTest and Ninabot are reviewed subsets (not automated bulk adapters). 50 raw Strata files have numerical staging, 14 unsupported; 9 of all 64 have related README review, not raw equivalence. Keep all 64 outside strict rankings until metadata binding and dedup against README reviewed data. 81 candidate RigBase primary links (grouped by exact URL) are prioritized; they are not 81 verified reports. External license and schema review still needed for LocalMaxxing and others. Forecast model deferred until held-out comparable workload coverage. Verified BOMs, measured wall energy/task outcomes remain absent. The archive contains generated outputs; source pins, seeds, code and manifest are in Git; full bulk JSONL/SQLite remain in the ZIP, not committed.
