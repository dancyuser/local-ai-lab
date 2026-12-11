# Source intake — 2026-12-12

20 screenshots, repeated views deduplicated. Incidental unrelated feed content excluded. See sources registry for URLs and evidence status. Exact original X IDs not guessed.

## P0: Strata, Magnitude, DSX
ParkK's Dec 8 community comparison (B09–B14): RTX 3080 Ti 12 GiB + Ryzen 5600 + 16 GiB RAM, Qwen4 IQ3_XXS GSQ-RCO, BF16 ngram, q4_0 KV, 192K configured. Decode AIME 65.7→236.7, HumanEval+ 57.7→180.4, 190K 30.8→125.3 tok/s. Prefill 32K 2394→3659 and 190K 1799→4087. Peak 282.7. Exact engine commits, filled context logs, acceptance, power, repeat count not established. Compare Strata v0.2.29 DFlash2 to MTP: on RTX3060 IQ2_S median 120→133 tok/s over 15 prompts × 5 runs at 1/8/32K; different baseline from ParkK. DFlash2 CUDA kernels documented sm75+, not proof CMP compatibility. See S20–S23. Test Russian output regression and cold prefill (S41/S42).
Magnitude S24/S25: hybrid streaming model weights, not full GPU residency. B15–B19 record 6/15 tok/s DeepSeek V4.1 Flash (249 GB), 28/79 tok/s Qwen3.8 Flash Next (66 GB) on RTX3060/3090; Inkling 2 Small 4 tok/s on 3090. Vendor tests, unknown context and power. Test same model/quant, cold/warm caches and useful task latency. 
DSX S26: 252GB T16 artifact, 2x3090 + 128GB RAM + i7-12700K, 40+ decode; 2x V100 PCIe 32GB + 108GB RAM 21–23 decode, 467 prefill on 123K prompt. CUDA 12.9 Volta build. Expert deferral changes computation: compare quality without it. 8x V100 SXM2 Volta engine (S27) outside power scope. Tier 1L added for 12GiB hybrid. No price or purchase commitment.

## Other research
- MFlashKV S28/S29: accelerator-driven KV storage, not weight replacement. MiniMax reports 99.4% lower storage cost/GB and comparable TPOT for M4 with sparse attention. CUDA requires Hopper+; remote uses RoCE. Dedicated expendable SSD; exclusive controller access and destructive writes. No consumer integration demonstrated. No evidence this caused a memory price decline.
- Rosetta S30: specialist binary understanding model, 26.4B base plus rank-32 LoRA; 91.41% on 454 OOD builds/169 functions; multi-turn repair 95.59%. Not general LLM benchmark; local quant/runtime unresolved. Only benign authorized evaluation.
- ARTEX/Mizan Chain S32/S33: 401 GB synthetic lab evidence, CC BY-NC 4.0. Defensive offline DFIR/log analysis; commercial consulting requires separate license. No raw dataset stored in repo.
- B200 S34: data-dependent switching activity and power cap reduce clocks/throughput. Use realistic prompts and warm runs; not a 10% correction factor for all GPUs. Screenshot power plot schematic, not AC measurement. 2018 PCIe anecdote unverified.
- Feynman S35/S36: science RL on GLM-5.3-Flash; 328GB FP8 base +14.6GB adapter; reference 8x80GB GPUs and dev SGLang. Tier X until verified home deployment.
- Theta S38/S39: weight-space model sizes 200M/1B/3B, not text LLM; research only.
- lxe S44/S05: library includes successes/failures from DSX/Q4X/QFNX/Q38X/Volta and Muse Kernel Challenge. DSX and Volta verified; other engines not yet individually reviewed.
- Spellbreak X-016/S12: author claims model modification preserves capabilities; primary article inaccessible; no endorsement or execution. Not an inference optimization.
- Qwen4 Cyber X-026: author chart shows MMLU-Pro 55→57%, tool calling 94.4→98.9%, hard LiveCodeBench 40.6→37.5%; not independently verified, demonstrates possible regressions. Keep M04.
- UME X-029/030: reported 2x speed and long context on 8GB, code/papers not identified. Watch only.
- Pixel-LLM X-031/032: BPE-equivalent training throughput for tiny models, not autoregressive decode. Unverified; no purchasing implication.

## Procurement delta
Measure existing hardware first. Add 12GiB Ampere candidates only if meaningfully cheaper than 24GiB/16GiB alternatives and acceptable energy/noise. Favor 2TB NVMe if large model or DFIR workload is planned; PCIe lanes, sustained random read and endurance matter more than headline sequential bandwidth. 64GB RAM modular path to 128GB, no advance bulk purchase. Preserve 1000W AC cap; no inference power measurements for new records. Separate GPU-resident, host-resident, and storage-streamed model fit. No raw screenshots or private records published.
