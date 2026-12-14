# Procurement — Tier 2 first

[ADR 0008](../decisions/0008-tier2-first.md) governs; [canonical tiers](../builds/tiers.json). Earlier Endgame-first expansion and weighted scoring are historical.

## Target and sequence

1. Tier 0: inventory existing devices, test useful tasks and qualify electrical/cooling constraints before load.
2. Tier 1: one GPU, <=100000 RUB all-in, 64–128 GiB RAM, 1–2 TB SSD. Prefer reusable single-socket base through Tier 2.
3. Tier 2: exactly two GPU pools, 24–48 GiB aggregate target (higher by replacement if justified), 128–256 GiB RAM, 2–4 TB SSD; effective 256–512Ki context conditional on quality. 700 W preferred and 850 W upper modeled AC screen; separate 1000 W actual ceiling and circuit qualification.
4. X99, KRPA and H12 possible permanent platforms; ROMED8/WRX80 alternatives if justified. Eight channels/Gen4 desirable not mandatory. Document two suitable GPU connections with simultaneous storage and ECC/RDIMM capacity; no premium solely for Tier 3.
5. Compare RTX3060, 4060Ti/5060Ti 16GB, 3090, professional alternatives and conditional native V100 PCIe. CUDA/Linux primary. One GPU first; add/replace on measured limitation. No automatic pooling or unqualified modifications.
6. Compare full delivered cost, net lifecycle costs, retained assets, delayed resale, useful task quality, wall energy, stability and noise. No score overrides hard gates.
7. Tier 3 optional only after measured bottleneck.

## Hard gates and evidence stages

- Pre-purchase: exact board/CPU/BIOS, DIMM type, two-GPU/storage topology, geometry, PSU revision/cables, cooling, full delivered cost, condition, stock and protected test/return terms.
- Physical acceptance: actual ECC operation, negotiated links, concurrent storage, health tests, sustained runtime/task quality and measured AC after circuit review. Quote and CI are not physical qualification.
- Unknown gate = hold; explicit infeasibility preferable to incomplete basket. New PSU and boot SSD preferred; used GPU/RAM subject to acceptance. No purchase approved.

## Tools and evidence

- [Market Watch](../docs/market-watch.md), [Avito playbook](avito-playbook.md); [historical watchlist](avito-watchlist.json) discovery only; current [targets](../marketplace/watch/targets.json).
- [Retail/SSD review](../docs/retail-components-2026-12-13.md), [historical price ceilings](price-ceilings-2026-12-12.md), [market reassessment](market-reassessment-2026-12-12.md): dated evidence, not current quotes.
- [Tier 2 planning](../docs/tier2-first-2026-12-14.md), [qualification](../docs/tier2-qualification-2026-12-14.md), [resale](../docs/lifecycle-resale-2026-12-14.md): scripts/tier2_planning.py primary; legacy multi-GPU reports historical/optional.
- [Active backlog](../docs/backlog.md). Previous procurement policy remains available in Git history.
