# Procurement

1. Verify power budget and measure existing equipment.
2. Test small models on existing devices before purchases.
3. Select target GPU and motherboard together: physical spacing, PCIe electrical lanes, Above 4G, BIOS, driver support, RAM channels.
4. Prioritize reusable PSU, case, cooling, 1TB+ NVMe, 32–64GiB RAM. Select actual PSU on measured demand and headroom.
5. Compare RTX 3090 and 5060 Ti 16GB; CMP 50HX only after verification. Do not buy V100 carrier or six-slot mining platform first.
6. Add second GPU only when tests demonstrate memory or throughput bottleneck.

Hard gates: electrical limits, verified compatibility, used equipment health, total upgrade cost. Score capacity 25%, cost 20%, efficiency 20%, software 15%, upgrade 10%, reliability 5%, noise 5%. Unknowns block purchase recommendation. Prices are historical observations, not offers.

## Dec 12 update
Tier 1L: compare 12GiB Ampere with 24GiB 3090 using Strata/Magnitude; no purchase until price and useful-task test. 2TB NVMe preferred if multiple 200GB-class artifacts or defensive dataset planned. Assess random I/O, thermal throttling, endurance and lanes. 64GiB RAM expandable to 128GiB; 128GiB specifically justified by DSX reference, not mandatory on day one. V100 PCIe 32GiB re-enters watchlist; SXM2 carrier still deferred. Keep 1000W AC ceiling.

## Superseding policy: Endgame-first
See [ADR 0002](../decisions/0002-endgame-first.md). Base chosen against Tier 3 before GPU purchase; target 3–4 GPU connectivity, 256–512GiB RAM, 8–16TB NVMe, 96–128GiB VRAM under 1000W AC. Prefer SP3 and compare WRX80/dual X99; verify full topology and lifecycle cost. New scoring in ADR 0002 supersedes previous score. If <100k start cannot fit scalable base + GPU, stage the acquisition rather than silently compromise expansion.

## Lifecycle update
[ADR 0003](../decisions/0003-power-lifecycle.md) permits replacement/resale as well as adding GPUs. Track [price history](../marketplace/price-history.json), compare net upgrade cost and retained capacity per watt. Four slots are expansion options, not required population. No assumption of depreciation rate.

## Plateau-first update
NVIDIA CUDA/Linux primary, AMD GPU alternate not mixed baseline. Acquire one GPU first; verify 95%/90% performance gates before adding or replacing. Track professional low-power GPU candidates, same-vendor heterogeneous layer/expert splits and cooling/PSU requirements. See ADR 0004.

## Current RAM and marketplace policy
[ADR 0006](../decisions/0006-right-sized-ram.md) supersedes earlier RAM targets: 64–128GiB start, 128GiB preferred, 256GiB endgame, 512GiB optional; no 1–2TiB requirement. [Avito playbook](avito-playbook.md), [search queries](avito-watchlist.json). No live offers verified in this update.

## Retail component qualification — 2026-12-13
See [retail components and SSD fit](../docs/retail-components-2026-12-13.md). New case, PSU, fans and boot SSD preferred subject to cost; used ECC RDIMM lots remain candidates. No catalog-only observation qualifies as an actual checkout price. First boot: native M.2 on CH8 subject to UEFI test; SATA fallback on X10DRD-iNT until PCIe NVMe boot proven. No architecture change.
