# Source review — 2026-12-11

## P0: tests before hardware purchase
- Nanbeige4.3-3B (S08/S09): 4.17B total, 3B non-embedding, looped Transformer. Maker reports SWE-bench Pro 67.85%. Pixel 8a report: 2–3 tok/s, engine and quant unknown. Test short and long document QA on existing devices, not just coding. No conclusion about parity with frontier models; different harnesses and reasoning budgets.
- Nemotron-Cascade 14B (S01/S10/S18): Cascade RL paper originally submitted in December 2025. Reported advantage on specific LiveCodeBench tests over DeepSeek-R1-0528 does not establish overall superiority. Community Q4_0 file 8.54 GB. Candidate for 12–24 GiB GPU, context overhead must be measured.
- Qwen4 GSQ-RCO (S02/S13/S14): IQ3_XXS 14.03 GB GPU-resident weights; external BF16 ngram 40.96 GB, Q8 alternative 21.76 GB. Five-task recovery 100.2% with BF16 table and xhigh reasoning. 16 GiB is a conditional candidate; 20–24 GiB offers headroom. Check actual file size, peak memory and disk I/O. No verified consumer-GPU speed yet.

## P1: software research
- Inference Techniques (S05): searchable library with references, CC0 original material; upstream terms remain applicable. Use it as an index, not as evidence of blanket performance gains. Filter by architecture and verify original implementation.
- Model selector (S03): compare hardware fit detection and memory estimation with llmfit; not a new inference engine. Audit installers and dependencies, do not execute untrusted automation. Author benchmark is not independent.
- Qwen4 Cyber and AtomicChat variants (S04/S11): model cards exist. Compare on benign defensive tasks and general task quality, provenance and licensing. Download counts or refusal rates are not quality evidence.
- TSecBench (S07): CyberRadix score is system-level, involving a base model, agent and tools. Useful for understanding evaluation methodology and defensive validation; local deployment and reproducibility not established.
- The screenshot ranking of security agents (X-009) is subjective; no common benchmark or local-run evidence. Named projects: Decepticon, Shannon, PentAGI, ARTEX, Pentest-Swarm-AI, Cairn, AIRecon. No ranking adopted. Any evaluation must remain within an authorized isolated lab.

## Watch only
- Network of Theseus (S06/S19): training-time architecture transformation, not a runtime switch. No evidence that existing workstation GPUs should be replaced because of it.
- DDR price screenshot (X-011): missing series, region, product specification and primary data. Do not translate it to Russian used-ECC prices.
- Spellbreaker (S12): article inaccessible; no verified technical claims.
- Unmatched X posts: retain IDs and pending status.

## Speed
No consumer-GPU token/s predictions for the new artifacts until a comparable run or a defensible model-specific estimate is available. A memory-only estimate is not adequate for MoE, looped layers or SSD-backed embeddings. Store estimates with assumptions and separate from measurements. Prioritize total task latency, reasoning token count, TTFT and joules per solved task.
