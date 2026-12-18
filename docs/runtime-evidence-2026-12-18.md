# Qwen4-35B-A3B on one 24 GiB GPU - 2026-12-18

RT-01 / EV-01 / LAB-01. Public evidence only. All speeds below are source reports. No local hardware runs, price updates, ranking changes or purchase clearance. Source numbers refer to S-RT-20261218-01 through -09 below. The model card [S86](https://huggingface.co/Qwen/Qwen4-35B-A3B) specifies 1,048,576 native tokens. Runtime limits, filled prompts and task accuracy need separate verification.

## First experiment for LC256

Start with one RTX 3090 and qwengine 2.1, chunk 512 and k8v8 at 262144 configured. The 22.45 GiB claim [4] leaves nominal headroom of 1.55 GiB on 24 GiB. Record actual free VRAM before load and peak allocation during prefill and decode. The selector uses pinned host memory. A fit claim alone says nothing about time to first token (TTFT).

Use one request, no prefix reuse, loaded model, identical input token IDs. Report startup separately. Increase actual input from 16384 to 65536, 131072 and 196608 tokens. Log failures and retain a no-draft control. At the final input, 300 s allows 655.36 input tok/s only if all other overhead is zero. With 30 s of overhead the floor rises to 728.18 tok/s. Time the whole request to first token. For each point run three times, keep every result, peak RAM, wall power and generated tokens/s. Verify exact values from early, middle and late passages and rejection of absent facts. Separate warm-cache turns.

Repeat with Strata 0.2.34 / Qwen4 engine 0.1.84 [2] where supported. Pin engine, quant, PLE and draft hashes. Use Q4_K_S first for input-heavy work and Q3_K_XXS for longer generation. Test a 16K control before increasing context. Keep GPU, driver and artifacts fixed across single-socket X99 and SP3. Record PCIe link, RAM channels, CPU feature flags, disk reads and PLE placement. No paired host result yet. Neither LC512 nor LC1024 follows from this test.

## Why generation speed changes the ranking

Strata 0.2.32 / engine 0.1.81 [1], RTX 3090, 128K configured, 16K prompt, Q8 table, MTP. Q3 used prerelease weights. Same-top-answer is a 36-probe agreement measure over 5760 tokens.

| GSQ-RCO | Read tok/s | Write tok/s | Agreement | Model file | RAM + graphics estimate |
|---|---:|---:|---:|---:|---:|
| Q3_K_XXS | 3504 | 379 | 94.2% | 14.46 GB | 36.2 GB |
| Q4_K_S | 4606 | 211 | 97.1% | 20.92 GB | 42.7 GB |

Illustrative serial time = input/read + output/write. With 16384 input, 512 output takes 6.03 s Q3 versus 5.98 s Q4. At 2048 output it is 10.08 versus 13.26 s. Crossover is about 532 output tokens. Ignore the tiny 512-token difference for selection. Fixed costs, sampling and acceptance vary. Do not extrapolate to 196608. A separate 3090/7700X report [9] configured 262144 but measured prefill only at 4K and 16K.

qwengine [4] reports 506 then 320 tok/s for two greedy coding turns with DFlash2 versus 177 then 180 without drafting (65536 configured, chunk 2048). Its 5000 input tok/s is pp4096 without drafting. These measurements cannot establish a head-to-head winner over Strata. A separate Linux 4080 SUPER 32 GB + 3090 report [3] on Strata 0.2.33 engine 0.1.83 found Q4_K_S failed around 13K while UD/Swift Q4_K_XL passed. Retest before using a split. Single-card behavior and current fix status remain open.

## Lower-memory alternatives

FLACT [5], RTX 4060 Laptop 45 W, i7-13620H, 32 GB DDR5. Warm 384-token Rust example reached 117.5 generated tok/s. The agent case reused 98.6-99.7% of the prefix. Compare like retrieval workloads instead:

| Needle test | Read tok/s | Write tok/s |
|---|---:|---:|
| 16K | 1452.4 | 109.5 |
| 32K | 1273.9 | 94.5 |
| 64K | 1015.5 | 83.4 |
| 118K | 740.0 | 49.0 |

All four reported exact retrieval. The host computes cold experts. Without AVX-VNNI this revision falls back to scalar execution. Check actual dispatch before comparing legacy hosts. The 45 W figure covers the laptop GPU only.

EXL3-KFC [6] reports 15.88 GiB full model buffers at 3.25 bpw plus a 20.80 GB host PLE file. On 16 GiB that leaves just 0.12 GiB nominally before KV, workspace and other allocations. Test 3.00 bpw (14.74 GiB buffers) or explicit offload first. No 16 GiB qualification.

## Separate research tracks

SGF [7] reports ~19 MB of resident state on Gemma 4 E2B with disk-backed recall. Measure storage growth, cold recall latency and answer fidelity independently. Ocyroe [8] reports up to 4.19x on Qwen3 sizes 4B to 14B. Do not credit either result to Qwen4 on Ampere.

## Sources

1. <https://github.com/Niko1221/Strata/releases/tag/v0.2.32>
2. <https://github.com/Niko1221/Strata/releases/tag/v0.2.34>
3. <https://github.com/Niko1221/Strata/issues/9993>
4. <https://github.com/satellitedown/qwengine>
5. <https://github.com/fashffffffff/flact>
6. <https://huggingface.co/spiritbuun/Qwen4-35B-A3B-EXL3-KFC-3.25bpw>
7. <https://arxiv.org/abs/2612.17084>
8. <https://arxiv.org/abs/2612.26162>
9. <https://github.com/Niko1221/Strata/blob/main/docs/COMMUNITY_BENCHMARKS.md>
