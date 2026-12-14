# Performance prediction pilot — 2026-12-14

## Reuse prior work rather than replace it
- [llama.cpp llama-bench](https://github.com/ggml-org/llama.cpp/blob/master/tools/llama-bench/README.md): existing reproducible pp, tg, combined pg and depth sweeps; use its JSON/JSONL output, not another synthetic microbenchmark. New offline adapter retains the distinct protocols and requested lengths, not task-quality or filled-context claims. Existing lab v3 measures evidence retrieval separately.
- [Vidur](https://github.com/microsoft/vidur), [MLSys 2024 paper](https://arxiv.org/abs/2405.05465): operator profiling + predictive modeling + scheduling simulation. Reuse design (measured operator profiles before system prediction); existing data centers are not consumer hybrid rigs. Not installed or ported; investigate integration after exact profiles.
- [GenZ / ECHELON](https://github.com/astra-sim/GenZ-LLM-Analyzer) and [LLM-Viewer](https://github.com/hahnyuan/llm-viewer): roofline and multi-tier resource modeling. Use per-resource byte/FLOP demand and explicit capacity basis, not advertised TFLOPS as throughput. No copied upstream code. Future simulator evaluation must check release, architecture and license.
- [GroupKFold](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html): dependent records must stay together. Current stdlib grouped median is transparent and does not require fitting a model; later reuse sklearn grouped validation once physical host IDs exist.
- Reuse existing project normalized SQLite, platform_rows, stage2 exact bindings, eligible_basalt and log-context interpolation. No second canonical dataset or raw double-count.

## Build derived feature ledger
```sh
python3 scripts/community.py build
python3 scripts/performance_prediction.py build
```
Derived out/prediction/features.jsonl (one row per normalized metric), summary.json, grouped_basalt.json, context_curves.json, training.jsonl. Includes per-device VRAM/PCIe/power cap, CPU/RAM/OS, model/quant/version, provenance and measurement semantics. Null is not zero. Source evidence class preserved, field-level exclusion reasons separate. All existing external rows have unverified physical host, artifact-to-runtime binding and task quality; strict training export deliberately empty. Source paths and metrics are sanitized previously; review generated data before publishing. Raw bindings only annotate count per run, do not imply every metric has raw evidence.

Leakage groups are union-find components over system/configuration signature, canonical link, campaign and explicit experiment ID; all 222 V100 matrix rows from the known SXM2 lab are grouped together under the actual v100-vllm-matrix source ID, enforced by CI. This is deliberately conservative for screening, not proof of duplicate experiments or independent physical hosts; missing identifiers can still leak. Basalt cohort controls reused (not matched CPU, power caps or verified artifacts; descriptive only), leave-one-group-out median, >=3 groups, MdAPE <=25%, max <=50%, observed range not confidence interval. Small or high-error cohorts abstain. Basalt targets are not actual context. Strata same-report same-arm log-context interpolation restricted to fresh, actual context, no duplicate points, >=3 points and interior holdout. No extrapolation/new-host claim, no pooled cross-engine or cross-model ranking. Report-level quality/failure gaps remain.

## Conditional resource model
```sh
python3 scripts/performance_prediction.py roofline --scenario benchmarks/examples/roofline-dense-illustrative.json
```
For each explicit resource, time = demand per output token / capacity per second. Perfect overlap max(times) and serial sum(times) are two idealized scenarios, not guaranteed bounds for real kernels. Need actual demand including weight reads, KV, routing, PCIe transfers and speculation. No assumption that total weights are read per token in MoE or that nominal GPU bandwidth is sustained. No prediction emitted. Illustrative 9 GB / 300 GB/s -> 33.33 modeled tok/s ideal overlap; nominal/assumed input, not measured. Unknown resources remain unknown. No AC estimate from board power.

## Hybrid memory and MoE
```sh
python3 scripts/architecture_memory.py --model-id M02 --context 262144 --streams 2 --kv int8 --bits 4
```
All 35B parameters at hypothetical uniform 4 bits = 17.5 GB payload; 3B active is not storage or traffic. Reuse Strata main-KV facts from context/profiles.json, including block-format overhead: 10560 B/token int8; 2 independent 256Ki sequences = 5.15625 GiB. Architecture state, draft, buffers and full memory stay null. Not an exact artifact size, hybrid state calculator or automatic executable placement. M02 reported artifact sizes remain separate in registry.

## Native profiling adapter
```sh
python3 scripts/llama_bench_import.py --report out/llama-bench.json --out out/llama-bench-normalized.json
```
Generate reports using an already installed reviewed llama-bench and its documented output options, after electrical/memory review. Adapter accepts pp/tg/pg and depth, average and standard deviation, version and key runtime settings, redacts model path and raw logs. Does not execute or upload. Requested pp/tg/depth not proof of full context; combined speed never decode. No quality score or physical host attribution.

## Practical source review
geerlingguy/ai-benchmarks issues #35, #39, #40 (2025 Vulkan Pi CM5 vs desktop) added as qualitative subsets. Same GPU and model names can give different pp/tg, and smaller OOM retries are distinct tests. R9700 #35 has anomalous slow large-model rows; cannot infer general ranking. These are not newly normalized benchmarks. 22/81 primary subsets reviewed; 18/64 raw files bound, 356/826 requests. Existing quantitative corpus unchanged.

## Next gates
1. Verify physical host identity locally with nonidentifying labels and run same artifact, backend, context, cache, quality across existing machines; pin build/config.
2. Native llama-bench pp/tg/depth plus lab v3 quality and AC waves; measure actual bandwidth, H2D and offload separately; no unverified circuit stress.
3. Compare Vidur/GenZ/LLM-Viewer on exact supported model/device and error, then adopt or adapt tested parts; no new custom simulator until evidence warrants.
4. Expand exact MoE routing/traffic, architecture state and placement; finish stage2; group-held-out calibration with independently checked host groups and empirical error intervals, abstain on OOD. No new purchase or performance certification.

The CI feature audit counts missing metadata per metric, not independent samples; a single row may have multiple blockers. Unknown output cap, verified concurrency, quality and AC power are explicit null fields. The training gate deliberately requires future independent provenance and does not yet expose a promotion workflow.
