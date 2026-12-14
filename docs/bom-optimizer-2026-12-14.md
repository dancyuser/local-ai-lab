# BOM optimizer v1 — 2026-12-14

## Upstream integration review (pinned)
- llmfit MIT: S264/S265. Use reviewed installed binary, `llmfit recommend --json --codes`, record `llmfit --version`; offline adapter preserves estimate basis, original fit and memory units (GiB despite suffix, disk decimal GB), group count and per-card VRAM. MoE mode omits KV from its memory_required formula. No automatic measured promotion. Current discrete profile schema retains host VRAM; cannot simulate arbitrary discrete GPU topology using --profile alone; no fabricated profile. Never execute returned verify_command or download/share automatically.
- Official gguf-py MIT S266: optional `gguf.GGUFReader` read-only adapter, aggregate tensor payload, quant histogram and architecture metadata. Installed version captured, commit not verified; no automatic install. Split numbering coverage not proof of matching shard identity. No tensor contents, paths or raw tokenizer metadata. Existing generic memory engine retained. Adapter tests use mock reader; real library/artifact not exercised here.
- GenZ/ECHELON MIT S267/S270: reviewed batched step modeling API and built-in hardware profiles. No exact candidate profiles, no calibrated consumer hybrid routing/SSD demand. Retain conditional resource model, do not substitute H100 for 3060. Vidur MIT S268: published A100/H100/A40 profile matrix mostly 4K, listed Llama3 16K; not ready for 256K–1M Strata. LLM-Viewer MIT S269: theoretical layer roofline; not measured. No simulator installation or integration claim. Use after matching profile and controlled validation.
- OR-Tools is a possible later solver for large combinatorial placement. At 70 explicitly curated combinations exhaustive enumeration is exact and auditable, no extra dependency needed.

## Reproduce
```sh
python3 scripts/community.py build
python3 scripts/hardware_resources.py
python3 scripts/bom_optimizer.py
python3 scripts/bom_optimizer.py --budget 100000 --context 262144 --require-dflash
python3 scripts/bom_optimizer.py --base-id MR9D-3060-PALIT-NV3
python3 scripts/llmfit_import.py --report out/llmfit.json --version "<recorded binary version>" --out out/llmfit-normalized.json
python3 scripts/gguf_metadata.py --artifact /local/model.gguf
```

Canonical offer IDs and existing price/allowance inputs reused. 5 platforms x 7 GPU offers x 2 SSD options = 70 hypotheses. Two 3060 offers (20k/26.5k), native V100 PCIe 16, 4060 Ti 16, 3090, 5060 Ti 16, Arc B60. No rejected prepayments, no mismatched multi-SKU listing header used. Prices historical, not stock or checkout. Dual socket excluded by default. Cost high <= budget and no hard blocks means planning eligible only. Cost bands crossing budget separate. Every candidate has eleven required unresolved verification gates. NV3 boot-only adds separate missing offload storage gate. Conditional AC using CPU TDP, nominal GPU, assumed other 60–120 W DC and 88–92% efficiency; not peak, transient, electrical validation or PSU rating proof. Normal 850 W and hard 1000 W project constraints, tier1 600 W target. No circuit load generated.

M02 memory uses existing GSQ-RCO registry scenario at default 256Ki allocated context, IQ2_S main weights, int8 main KV, Q8 table in host RAM. Separate GPU pools; arithmetic overflow only rules out that placement, not hybrid offload. Quality/overhead unknown. Optional DFlash requirement rejects only documented negative in specified Strata server. Arc backend alternative unqualified. No actual performance predicted.

Planning Pareto dimensions: minimize high price, maximize VRAM capacity, RAM, SSD endurance. No weighted sum or pretend decode estimate. Unknown objective not zero. Equal vectors preserved, not a unique winner. No verified performance frontier. Hardware resource outputs preserve nominal specs versus source-reported RAM/H2D microbenchmark fields per system/run; no SKU transfer. DIMM population upper count and rated payload ceiling only, not measured RAM bandwidth. 8x2133 MT/s -> 136.512 GB/s arithmetic; actual channels/clock verify.

Upgrade sketches: add or replace GPU, new historical GPU price plus explicit V100 cooling allowance, resale default zero or operator scenario; replacement net cost not entire BOM delta. Add retains distinct pools, additional PSU/chassis/cooling cost unknown, no verified link/cooling or usable total memory; no automated purchase. Full lifecycle optimizer still pending. All electrical and compatibility gates remain unknown; verified BOM registry unchanged.
