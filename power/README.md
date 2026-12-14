# Power budget

**Current policy:** [ADR 0008](../decisions/0008-tier2-first.md): two GPUs primary; 700W preferred / 850W upper modeled AC screen; 1000W actual ceiling subject to circuit qualification. Older examples and larger populations are historical/optional research.

AC estimate = (host DC + sum GPU DC) / PSU efficiency. Design ceiling 1000 W AC; prefer headroom, validate electrical installation and measure peak/steady loads. Example host 170 W and efficiency 0.90: 1x3090 at 250 W = 467 W; 2x = 744 W; 3x = 1022 W; 4x V100 at 300 W = 1522 W. Hypothetical, not measurements. Never equate PSU rating with draw. Record idle, peak, sustained, GPU power limit, wall meter, temperature and noise. No household details in public data.

## Dec 12 methodology update
See S34: B200 microbenchmark shows input data can change switching activity and power limiting; do not generalize its 10% effect to consumer GPUs. Test realistic prompts, separate prefill/decode, measure warm steady-state and peaks at wall, GPU board power and clocks. No new measured wall power in this intake.

## Superseding power policy
See [ADR 0003](../decisions/0003-power-lifecycle.md) and [equal-cap scenarios](scenarios.json). Prior 180W host assumption and mixed caps are illustrative only, not comparable or validated. Preferred 850W sustained, hard 1000W AC subject to circuit validation. S53–S59/S65 document external tests; no verified full-system worst-case yet.

## Plateau and cooling
[ADR 0004](../decisions/0004-plateau-cuda-thermal.md), [configuration matrix](configurations.json), [external plateau evidence](plateau-evidence.json). Host 180/260/380W includes 30/50/70W cooling; 92% illustrative efficiency. Ambient cooling outside station counted separately on circuit. No configuration validated by own measurements.

## Independent PSU test watchlist — 2026-12-13
See [retail component review](../docs/retail-components-2026-12-13.md): Focus GX-1000 ATX 3.0 and 3.1 and RM1000x ATX 3.1 certificates identified; exact sample/revision match and full test metrics remain purchase gates. Do not equate 1000W DC rating with 1000W AC ceiling.
