# SAGE, Apple unified memory and serving runtimes — 2026-12-14

Scope: primary README/results/release documentation, not independent reproduction. Source IDs S252–S263. GitHub READMEs pinned to commits; release notes dated and tagged. No new numeric rows are promoted to the comparable community corpus during stabilization; full measurement extraction/protocol review belongs to step 2. No downloaded software executed.

## SAGE: evidence and implications

[SAGE results](https://github.com/ElodineOfficial/SAGE/blob/59a372201b2024db373aebebec5a24fabed14991/RESULTS.md): one Windows 11 system, RX 9070 XT 16GB, Ryzen 9700F, DDR5-6400 32GB, llama.cpp ROCm b1348, Kingston NV3 1TB x2. Author's November 15–December 7 campaign. Governor duty cycles work and rest based on read-only sensors; no clock/power/fan changes. GPU board watts and GPU joules/token are not system AC energy. Raw logs not inspected, code not present in the inspected two-file repository, license not established.

| Gemma 4 12B UD-Q4_K_XL | Decode tok/s | Board W | Board J/token | Hotspot mean C | duration |
|---|---:|---:|---:|---:|---:|
| Ungoverned | 62.3 | 324 | 5.19 | 94.4 | 1.3 min |
| 80C target | 45.4 | 215 | 4.69 | 79.90 | 7 min |
| 75C target | 37.1 | 179 | 4.80 | 74.89 | 20 min |
| 70C target | 28.5 | 144 | 5.01 | 69.86 | 7 min |
| 65C target | 24.6 | 127 | 5.11 | 64.86 | 7 min |

At 80C, board J/token improves ~9.6% while decode drops ~27.1%. At 75C, decode drops ~40.4%. Neither passes our 90% throughput plateau gate. Long-lived host energy could erase the GPU-only gain; test AC joules/task, noise, latency, sensor failure and hardware safety independently. Software pacing does not bound instantaneous load.

Gemma 4 31B: Q4_0 5.20 tok/s for 20 min; Q8_0 2.29 tok/s for 5 min. Different precision and split, not equal-quality comparison. 25-second split sweep peaked at 53 GPU layers (7.65 tok/s, 84W); 61 layers dropped to 7.32 at 144W with 6.7GB reported shared GPU memory. Windows memory residency/spill and CPU limits matter. The two Kingston NV3 drives read 4.58/5.76 GB/s with four readers; mmap model decode 8.29/7.90 tok/s over only ~30 generated tokens after warmup. Does not prove sustained SSD weight streaming; distinguish page cache and actual I/O. External USB box failed writes; not a generic HDD throughput benchmark.

At configured 16K, two cache/checkpoint flags jointly stopped the reported memory growth over 95 min/21 turns, while decode decreased as the actual prompt grew. Record OS committed memory, resident memory, pagefile, GPU memory and cache reuse separately. Do not universally disable prompt caching: test interactive repeated requests and cold requests.

## Serving / Apple comparison

| Source | Role | Relevance |
|---|---|---|
| [MLX](https://github.com/ml-explore/mlx/blob/30cf178bb981dfe50d6a24ac9def412f16c1bce2/README.md) | Array framework, unified memory on Apple, Linux CUDA/CPU packages | Apple memory pool is not additive RAM + VRAM; Linux backend does not imply identical memory or kernels |
| [MLX LM](https://github.com/ml-explore/mlx-lm/blob/ba37bdb78c9990b248a22a3b9994eb30722ace08/README.md) | LLM runtime, quantization, distributed inference, rotating KV, cache | Quality test for evicted context; exact quant, model revision, prefill size |
| [Splash](https://github.com/incoai/splash/blob/2589261feaeb32d6b50e64ae95ca90ea1c9f4e4d/docs/performance.md) | Apple Metal DFlash2, memory planning and batching | Candidate benchmark source and efficiency competitor; not native Linux engine |
| [oMLX](https://github.com/jundot/omlx/blob/d1fe085c990079a069573c0ea1e92b5176420a3a/README.md) | Persistent hot memory/cold SSD KV, batching and model swaps | Cache identity, invalidation, restart, IO volume, write endurance, correctness |
| [vLLM](https://github.com/vllm-project/vllm/blob/b57554f3f2200b09ac5a00859cbe6499ae58d7bf/README.md) | PagedAttention, batching, chunked prefill, prefix reuse, TP/EP/PP, speculative decoding | Primary high-throughput candidate; Volta custom backend not upstream guarantee |
| [SGLang](https://github.com/sgl-project/sglang/blob/4ab3db3b570f1eaaff2910297dcd109fd0a6b03b/README.md) | Agent-serving, NVIDIA/AMD/Intel/Apple and other platform paths | Compare exact kernel/build/quant and latency/concurrency; feature parity not implied |
| [Ollama MLX](https://ollama.com/blog/mlx) | March 30, 2026 preview | March 29 tests used NVFP4 vs older Q4_K_M; 0.19 int4 1851 prefill/134 decode claimed but no exact matched comparison in text. Historical vendor report. |

### Selected external results, held outside rankings

Splash 1.0 September tests on M5 Pro 16-core GPU/48GB, selected coding prompts, 1024 output cap, reasoning enabled: Qwen3.6-35B-A3B 210 decode, 2011 prefill at 32K, cached 32K replay TTFT 123ms, four concurrent aggregate 357 tok/s; Qwen3.8-27B 74/363/282ms/170. Later same-GGUF UD-Q4_K_M comparison with llama.cpp Metal e6ab7c1 uses greedy prompts and M5 Pro 20-core GPU or M3 Max 40-core GPU (distinct from launch tests). On M5 Pro 35B decode 175 vs 69; 27B 74 vs 16 without MTP / 27 with MTP. Top-token agreement is not downstream task quality. The 24GB Mac Qwen4 row is explicitly absent; do not assign capacity-tested speed. Separate SSD cache experiment: six clients, 30 min, 26GB writes/36GB reads; not a general endurance rate.

[oMLX 0.8.3](https://github.com/jundot/omlx/releases/tag/v0.8.3) reports Hy4 Flash cold 5.8K TTFT 9.75→7.78s, next turn 6.57→5.37s, 17K M5 Max prefill 660→743 tok/s; different PR comparisons, not one controlled experiment. Engram table offload 124.7→87.7GiB and long-prompt SSD writes 1.24→0.50GiB are separate optimizations. Release notes explicitly invalidate incompatible old cache blocks and fix lost turns after cache hit.

[oMLX 0.8.4](https://github.com/jundot/omlx/releases/tag/v0.8.4) Inkling-2-Mini-oQ4e-mtp, Lightning MTP, M5 Ultra, 512 output tokens, temp 1.0: 4K prefill 3733→5620, 128K prefill 1895→4239, 128K decode 56.2→112.1, two concurrent aggregate decode 84.4→220.3 tok/s. Separate quality experiment LoopCD improves reported ARC-Challenge 69.62→71.93%, HumanEval 152→155/164 at 9–13% decode cost; not general quality guarantee. These figures are not independent reproduction or comparable to Qwen4 on discrete GPUs. Need exact machine memory, build, artifact hash, prompts, repetitions, cache state and wall energy before procurement use.

## Proposed tests for next steps

- Keep discrete GPU Linux/CUDA baseline, Apple as separate integrated system alternative (purchase/lifecycle cost and fixed memory ceiling). No architecture or BOM approval.
- Compare fresh prefix, repeated prefix, restart/reload, partial hit, cache eviction, changed model/quant/template, session isolation; verify quality and exact token lengths, cold/warm TTFT, actual SSD read/write, P95 and wall energy. Distinguish KV cache from PLE/Engram/model-weight spill.
- Same-artifact split sweep, power-cap sweep and optional thermal pacing separately; no safety decision from software sensors. For Apple compare memory pool capacity and memory bandwidth with full system AC and usable task performance, not discrete-GPU VRAM totals.
- Queue tagged releases, SAGE runs and Splash performance protocols for manual metric extraction in roadmap step 2; no raw content redistribution or external software execution.
