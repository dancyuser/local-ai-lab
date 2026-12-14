# Public runtime source review — 2026-12-14

Scope: public upstream documents pinned to repository revisions. No executable code, binary, user outputs or benchmark dataset copied. No independent execution. All author claims descriptive; no new normalized runs, purchase approval, runtime validation or performance prediction.

## qwen4_fast vs Strata on RTX3090
Sources S290–294, revision d0e0fcf5b2a9223b30fd09f659c98610007fe9f5, Apache-2.0. Single GPU, author-reported Qwen4 UD-IQ4_XS, 64K INT8 KV, temp0, thinking disabled, 350W GPU cap. Host snapshot has 224 logical CPUs and two NUMA nodes; PCIe Gen1 x16 snapshot not loaded link. Hardware conditions are not a budget X99 equivalent. README identifies qwen4_fast v0.3.1 hybrid vs Strata v0.2.29 DFlash2. First-shard hash only (two shards), prompt hash prefixes match, complete artifact/draft hashes and request-level repeatability unresolved. No wall-power measurement; single board telemetry snapshots are not average energy.

| Task | Prompt tokens | qwen4_fast | Strata | Quality / finish |
|---|---:|---|---|---|
| API refactor | 21698 | 9995 output; 24.475s; TTFT3.992s; prefill5435.9; decode487.91 | 10006 output; 33.419s; TTFT4.501s; prefill4820.2; decode345.98 | both stop; syntax5/5, model tests21/21, hidden5/5 |
| DAG build | 12505 | 12288 output; 28.172s; TTFT2.299s; prefill5438.2; decode474.91 | 12288 output; 37.962s; TTFT2.609s; prefill4793.1; decode347.55 | both length stop, hidden4/5, not fully solved |
| HumanEval164 | varies | 151/164, 54.995s pure generation wall, 27516 completion tokens | 151/164, 102.047s pure generation wall, 26777 completion tokens | equal aggregate pass count, not necessarily identical individual successes |

The refactor wall ratio is 1.365; DAG wall ratio 1.348 but both truncated, not qualified completed-task throughput. HumanEval wall ratio 1.855, but reported decode 853.9/452.9 differs from total completion tokens divided by pure generation wall (500.34/262.40); denominator definition needs raw reconciliation. Do not normalize either as conventional C1 decode. Other reported rates also need per-request scope check. Cache count explicit zero only in Strata summaries, not established for both. The author comparison is a high-priority reproduction target, not a controlled conclusion. No 256/512Ki matched task evidence here.

## Other candidates
- S295 qwen4-fast-sm75, Apache-2.0, pinned cfe59d142e83ec66a0d1e1cd3dfa1b74514f2bfb. Single Quadro RTX6000 research results; inherited documentation from upstream is not sm75 evidence. 2 GPU results are llama.cpp reference, not proof of fork multi-GPU. Length-matched inputs have different token IDs and draft acceptance may differ. Keep separate from Volta sm70.
- S296 NInfer, Apache-2.0, pinned 10fed7e83b7c219f5c94af41de441cf2ad24c608. Main README uses CUDA13.4 development and RTX5090/DGX Spark presets; do not transfer to third-party forks or infer compatibility for earlier devices. Concurrency aggregate vs per-request and effective task quality separate.
- S297 2x2080ti-nvlink-44gb, pinned ba4005166ccac5c118bcc8e8a4a27e73a66247de. Modified 22GiB cards, NVLink, dual Xeon8358, 16 DDR4 channels; reported C4 aggregate 90.86 and 96.18 tok/s on short Russian prompts with 512 output per client. Not C1 decode, not a budget same-host comparison, no new purchase offer or stock proof. License not confirmed.
- S298 basalt-ada, MIT, pinned 0645787dabf45ef20904a30e22c9c5de04a03e84. Candidate; no qualified comparative numbers.

## Consequence
Tier2 remains two GPU endpoint, but test the best single-device runtime before choosing second GPU. Consider independent role placement for heterogeneous pairs as distinct from model sharding. Expand workload types beyond needle retrieval: fresh long document review, structured extraction, agentic edits with explicit correctness and output-cap checks. No driver patches, modified cards or unverified installation commands authorized. No change to budgets, energy constraints, or physical verification gates.
