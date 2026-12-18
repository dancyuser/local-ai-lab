# Runtime and model research — 2026-12-15

Scope: qualitative intake and selected author-reported claims, with public source checks. No independent benchmarks, new price observations, code execution, hardware qualification or procurement decision. Reposts of the same campaign are not independent evidence. Exact artifact hashes and raw reports remain required for promotion into normalized measurements. Keep private intake material outside GitHub.

## RT-01 / EV-01: Strata

Public release notes: https://github.com/Niko1221/Strata/releases/tag/v0.2.31 and https://www.stratat.com/en/releases/v0.2.30 . App 0.2.31, Control 0.1.80, Qwen4 engine 0.1.79; separate app/engine/model pack versions. Release fixes updating v3 from 0.2.29, preserves custom GGUF MTP, adds ModelScope as hash-checked download source. Known limitations: forced q4-lite with nonresident experts can still be 2.5–3x slower than v2; default routes avoid this on some backends. RTX5070 Compact v3 main route reported ~18% slower at ~100 tokens, faster from 1K. Intel Windows 0.1.79 package restricted to Arc Pro B70/B65; AMD Qwen4 picture support remains off. Do not infer universal cross-device gains.

Community report (original status permalink not established): PG199/A100 DRIVE, GA100 sm80, reported 32GB, Qwen4 UD-IQ4_XS, N-gram table 10.73GB in RAM, all 10240 experts resident on GPU. Reported old/new rates tok/s: no draft short 131.9/137.4, 32K 122.3/127.0, 64K 119.0/123.5; MTP2 short 181.5/187.9, 32K 163.0/181.8, 64K 144.8/171.8; MTP3 64K 120.7/149.0. DFlash2 224.8 vs new MTP2 188.2 on a reported short-input/512-output workload; reported 91.1 at 500K retrieval+summarization. Claims of draft memory reduction and better expert placement are leads, not portable guarantees. MTP2 long code output cleaner than DFlash2 in one author's report; DFlash2 reportedly emitted rejected draft text. Reposts not counted. No full manifest, actual per-request tokens, cache state, repetitions, wall power, raw quality or independent verification. Do not transfer A100 DRIVE results to 3090.

Priority trial: exact v2/v3 packs, old/new MTP, DFlash2 and no-draft arms, same artifact where possible, separate artifact changes from engine changes, fresh/warm 32/128/256/512Ki, short prompts, long code and Russian document audit, completion correctness and wall joules. Record resident/cold experts and RAM/SSD traffic. Check supported backend and GPU architecture before running.

## SoloSpec

https://nvlabs.github.io/SoloSpec/ ; https://github.com/NVlabs/SoloSpec . Public project explains LoRA-enabled bidirectional draft and adapter-disabled causal verification with shared prefix KV; target-distribution preservation under exact arithmetic. Author claims up to ~3.7x; reported Qwen3.8-27B RTX PRO 6000 ~3.07x two-pass and research one-pass gains, batch=1; no demonstrated 3090/3060/Volta speed in this intake. Adapter-specific training and runtime integration needed; do not assume all model/engine combinations are available. Compare same base weights/quant, adapter revision, output parity/distribution, acceptance length, extra state, memory, TTFT, decode, actual task and AC. Check license and available serving patches before adoption.

## QUASAR and PLE

https://arxiv.org/abs/2608.13966 (abstract reviewed; v2 Oct 5). QAT reconstruction research. Candidate model cards https://huggingface.co/QUASAR-QAT/Qwen4-35B-A3B-GGUF and https://huggingface.co/QUASAR-QAT/Swift-Qwen4-35B-A3B-GGUF ; direct base card inaccessible in this review, do not treat screenshot numbers as verified. Reported Q2_K_XL 14GB, AIME70%, GPQA79.8%; Q4_K_M 21.54GB, AIME79.2%, GPQA81.8%; secondary summary refers to RTX6000 Ada, no independent AMD/Vulkan confirmation. Compare exact GGUF plus external N-gram table size, tokenizer, split, actual occupied VRAM and task accuracy. Lower KLD alone not task success. Separate Swift fine-tune from QAT.

Community lead: higher-precision Q8/BF16 N-gram table may improve accuracy with SSD streaming; original post permalink and raw comparison unavailable. Verify exact compatible PLE format, disk footprint, cache behavior, IO latency, quality and write endurance. Do not count table as free memory or confuse PLE with KV offload.

## DeepSeek V4.1 Flash 1214

https://unsloth.ai/docs/models/deepseek-v4.1-flash (updated Dec 14) ; https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF ; https://magnitude.dev/models/deepseek-v4.1-flash (catalog updated Dec 4, predates 1214). Unsloth describes 552B backbone plus 196B Engram, nominal 1M context; 233GB SSD minimum and 64GB combined RAM+VRAM for smallest offload route, 80/86GB combined for named 2-bit variants. Guide is vendor requirements, not proof of speed or sustained 1M quality. Separate 250GB advertised variant from 233GB minimum and precise GGUF/Engram manifest. Magnitude announcement screenshot claims early 2-bit 4K coding prompt: RTX3090+64GB RAM 12 tok/s, RTX5090+64GB 27, M4 Pro 48GB 15, DGX Spark 128GB 42. Original status permalink and raw measurements not established; Dec 4 catalog is not validation of 1214 claims. Archive claim 91.2% retention needs metric denominator, not generalized task accuracy. QAT/Unsloth/ISTA artifacts not interchangeable.

Tier2 implication: measure SSD reads, cold/warm latency, expert-cache hit rate, prefill/TTFT, sustained decode, quality, actual context and AC on exact 1/2-bit artifacts before changing BOM. Keep 2–4TB target; no larger purchase solely for these claims. 64GB combined memory does not mean 64GB VRAM or full-resident weights.

## Youtu-VL 2.0

https://huggingface.co/papers/2611.40926 . Author abstract describes 32B-A4B Base model, text-selective Engram, modality-specific experts, KDA/gated DSA, trained to 256K. Author page reports 50.00 WeMath and 79.61 RealWorldQA under common three-shot base-model protocol. No 1M quality qualification, local GGUF/runtime verification or post-trained assistant quality established. Test Russian document/OCR-like visual evidence, structured extraction, context recall and compatibility separately; do not infer superiority to much larger instruction models from selected benchmarks.

## Other research leads

- SelfForge-35B: https://joshuawarren.com/blog/selfforge-35b-a-coding-model-that-trains-on-its-own-work/ and https://joshuawarren.com/blog/selfforge-35b-the-deep-engineering-recipe/ . Author reports 174 to 189/240 held-out CUDA kernel trials, 36GB Q4_K_M GGUF, 889MB LoRA. Evaluate compilation, numerical parity, speed, test isolation and general coding; no autonomous execution of generated kernels on production host.
- Vals AI Harness Bench: https://vals-ai.com/benchmarks/harness-benchmark . Methodological lead: hold model fixed and compare agent harness, timeouts, task score, tool usage and cost. Not local hardware evidence. Apply task-completion/energy metrics to LAB-01.
- 900K/200–300 tok/s community claim: screenshot describes RTX5080 16GB, Ryzen 5800X3D, 48GB DDR4-3600, one slot, configured 921600 context, 32768 resident KV, mixed 8-bit K/4-bit V, 9216MiB conv cache, 12GiB resident RAM, DFlash2 spec6. Configured context != actual filled or effective context; no original raw run, speed/context alignment, memory trace or quality. Treat as reproduction target only, not hardware ranking.
- 2-bit KV Debye–Waller correction on Inkling-2-Mini: screenshot claim; primary method/code and full evaluation not established. No adoption before parity, long-context retrieval, latency and backend tests.
- Tierdeck https://aktor-lab.github.io/tierdeck/ inaccessible in this review; screenshot of near-frontier system ranking not evidence of delivered prices, power or complete BOM. High-budget systems out of primary procurement scope.
- Agent telemetry (Atel) and extreme 2-bit vs full-precision model-quality thread: original source and raw tasks not established. Track harness observability and task-quality protocols, not numerical benchmark promotion.

## Disposition

No changes to ADR 0008 or tiers, market registry, locked snapshots, numeric benchmark rankings or optimizer. Research priorities: (1) exact Strata versions and PLE/QAT quality, (2) SoloSpec integration compatibility, (3) DeepSeek disk/host-memory tradeoffs, (4) Youtu multimodal qualification. Use existing lab_v3, benchmark_campaign and controlled_experiments; no new infrastructure. All physical tests remain open. Public links reviewed as of date; mutable pages not immutable artifact pins.

## Follow-up
See [primary-source follow-up](runtime-evidence-followup-2026-12-15.md): version-specific compatibility, negative MTP result, previously bound mixed-GPU experiment and inconsistent DeepSeek memory estimates. Where estimates differ, retain both with source scope; do not treat earlier introductory figures as verified requirements.
