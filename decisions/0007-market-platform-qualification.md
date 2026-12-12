# ADR 0007 — Market-driven platform qualification
Date: 2026-12-12. Status: proposed, not purchase approval. ADR 0002/0004/0006 remain binding; no change to Tier capacity or AC limits.

## Evidence
- motherboard-20261212: 260 images, 87 sequential listing groups, AV-123/124 matched to existing observations; 85 new observations AV-125–209. Evidence ranges are 1-based inclusive ordinals of lexicographically sorted image filenames in the user archive. Repeated screenshots within a listing are not separate offers. No raw screenshots or seller personal details published. Additional variants are recorded in notes, not independent offers. Cross-batch identity beyond obvious matches is not proven; no listing URLs available.
- ram-20261212: 19 images, 9 groups, AV-210–218. Observed asking prices, not transaction/stock verification. Module count and price basis conflicts remain explicit.

## Proposed working order
1. AV-192 F8D Plus + 2x2680 v4 + 64GiB + two coolers, RUB 25,990, candidate for scalable low-cost base. 4x16 populates at most 4 of 8 aggregate channels; additional matching memory required. Vendor family S221 advertises 3 x16 + 3 x8, not proof of specific revision or concurrent links. Two CPUs 240W summed TDP, not wall consumption. No extra stress test offered; require return/test option before purchase.
2. AV-164 MR9D Plus + 2699 v3 + 64GiB, RUB 20,000, conditional single-socket budget baseline. S218 reports 2 x16 + x4; cannot satisfy ADR 0002 three x8+ GPU requirement as currently documented. Only as temporary platform with explicitly accepted upgrade loss, or after real topology proof. Pickup only.
3. AV-100 ASUS Z10PA-D8 RUB 7,142 board only, compare full BOM; AV-230-series group is identified by archive ordinal 230, NOT marketplace ID AV-230. The RUB 55,000 kit is not cost-competitive without other benefits. H97 notes documented slot sharing and M.2 limits. AV-166-series group by archive ordinal 166: X10DAL-i RUB 16,500 board only, 2 x16 + x8 (S219).
4. AV-169 unidentified six-slot dual RUB 22,000: exact model absent, catalog Lenovo contradicts image, 4 x16 + 2 x8 is seller claim only. Do not assume 80 CPU lanes all usable or 6 GPUs feasible. Experimental until full topology and tests.
5. AV-196 T8 + 2696 v4 + 128GiB DDR3 RUB 35,000: S220 explicitly lists that CPU, but actual 4x32 memory compatibility, speed and CPU stepping not verified. DDR3-1333 4-channel theoretical 42.7GB/s, not measured; no reuse on SP3. Not primary recommendation.
6. SP3 remains preferred long-term architecture if a full affordable BOM and PSB/BIOS compatibility can be established. Dual X99 is a conditional alternative, not an unconditional final architecture.

## Cost comparison
Illustrative unchanged non-platform basket: RTX3060 12GiB 23,000; PSU 12,000; NVMe 1TB 16,000; chassis 3,000; fans 2,000; reserve 4,000; total RUB 60,000. Add cooler allowance 3,000 if not included. MR9D 83,000; F8D Plus 85,990; T8 98,000. With illustrative 35,000 RTX5060 Ti 16GiB replace 23,000 GPU, totals 95,000/97,990/110,000. No verified full basket, current seller availability or delivered price. 1000W rated PSU is not a measurement or approval.

Standalone RAM evidence: AV-210 5,990 per 16GiB DDR4-2133 (brand and stock conflict), AV-211 6,999 per 16GiB, AV-214 17,000 per 32GiB total (module count conflict), AV-217 72,000 per 128GiB 4x32 DDR4-2666. AV-218 90,000 title 256GiB vs catalog 128GiB; exclude from normalized price benchmarks pending confirmation. 4x16 at 5,990 = 23,960; 8x16 = 47,920 before discount; 4x32 at 72,000 = 562.5 RUB/GiB. This materially favors verified bundles. Do not infer 8 matching modules actually available. 16GiB modules limit an eight-slot upgrade to 128GiB without replacement; 32GiB modules preferred for 256GiB endgame. Use DDR4 RDIMM only after QVL/test; avoid mixing RDIMM/LRDIMM/UDIMM, verify rank and speed.

## Qualification gate
- Exact PCB revision, BIOS version, CPU identity/stepping and 1-CPU/2-CPU slot map, each DIMM working; vendor specs and seller claims kept separate.
- Linux lspci -tv / lspci -vv negotiated width under load, all target GPUs enumerated, nvidia-smi topo -m, Above 4G and MMIO, NVMe coexistence. Test peer access where supported; not required for every runtime.
- MemTest86, full channel population/STREAM per NUMA node, CPU/GPU combined stress and VRM temperatures, wall power AC idle and sustained under 1000W cap; verify case spacing, fans, connector ratings and circuit before adding load.
- Obtain fresh delivered price, inventory, return conditions and test evidence; no unprotected prepayment; compare net upgrade loss, full endgame cost. Do not change accepted tiers or approve a purchase before evidence.
