# ADR 0002 — Endgame-first modular platform

Date: 2026-12-12. Status: accepted principle; numeric targets proposed, no hardware purchase approved. Supersedes ADR 0001 where minimal initial platform conflicts with expansion. One reusable base, populated in phases. Initial target <100k RUB; if incompatible with endgame, separate staged purchase timing/budget rather than silently buy a dead-end board. Hard design cap 1000 W AC for entire system, subject to electrical verification; target sustained 800–900 W for margin. PSU capacity is not wall draw.

## Requirements
- Endgame target: 96–128 GiB aggregate VRAM (higher capacity welcome), 256–512 GiB RAM, 8–16 TB NVMe. These are independent capacity targets; simultaneous feasibility must be validated. Aggregate VRAM is not transparently pooled.
- At least three GPU connections, preferably four, electrically x8 or better where feasible; verify PCIe generation, actual topology, root complexes, P2P, MMIO/Above 4G, physical spacing, risers, cooling and all GPUs enumerated together. 40 CPU lanes is a constrained floor, not proof; four x8 + two x4 uses all 40 before other CPU-connected devices. Prefer 64–128 CPU lanes and eight RAM channels.
- At least eight DIMM slots and validated 256 GiB maximum, preferably 512 GiB or more. Populate channels according to vendor guidance; avoid incompatible RDIMM/LRDIMM mixing; track future matched module availability.
- At least two NVMe endpoints; plan four or more via native M.2/U.2/OCuLink or validated PCIe bifurcation/HBA. No assumption that all advertised slots operate concurrently.
- Modular enclosure and power distribution; validate rated connectors/cables, PSU transient behavior, cooling, idle and sustained wall draw. A 1200–1600 W rated PSU is an option, not a requirement or authorization to exceed AC cap.

## Candidate classes
SP3 EPYC 7002/7003 single socket (H12/H13, S45–S47) is primary research path; WRX80 (H14/S48) alternative; dual X99 reconsider if cheap, topology and total wall power validated; single X99 (S49) constrained; mainstream AM4/AM5 only if exact expansion map passes or explicitly accepted as temporary. No final choice without used prices and BOM comparison.

## Power scenarios (illustrative, host 180W DC, efficiency 90%, no peaks)
4x24GiB at 160W each = 911W AC; 4x24 at 180W = 1000W, no reserve; 3x32 at 220W = 933W; 2x48 at 300W = 867W; 2x96 at 300W = 867W. These are power arithmetic, not verified stable limits or actual consumption; 160W RTX3090 performance unknown. Professional 48/96GB candidates H15–H17. Optimize useful task throughput, not card count. Additional RAM and storage can raise host demand.

## Procurement gate
For each base, record motherboard revision and CPU, lanes and slot sharing, RAM max and channel population, GPU geometry, storage topology, idle/loaded host W, PSU, complete start/end BOM, upgrade loss (net proceeds from removed parts), cost and evidence confidence. Reject unverified topology for recommended final BOM. Score upgradeability 25%, endgame capacity 20%, total lifecycle cost 20%, efficiency 15%, software 10%, reliability 5%, noise 5%. Safety/compatibility are hard gates. Software improvements may defer GPU purchases, never reduce the base expansion requirement.

**Correction:** power assumptions and capacity targets superseded by [ADR 0003](0003-power-lifecycle.md). Do not compare different per-card caps as a scaling test.

**Supersession (2026-12-14):** [ADR 0008](0008-tier2-first.md) replaces mandatory 3–4 GPU endgame expansion, old mandatory endgame capacity and scoring. Same-base modularity through Tier 2 remains preferred; Tier 3 not a purchasing gate.
