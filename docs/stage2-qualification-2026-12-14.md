# Stage 2 — qualification, first incremental pass

Base: locked 1043 runs / 9296 metrics. 30 reviewed profiles, 155 numeric observations, 20 new reviewed observational comparisons. Result: 1073 runs / 9451 metrics / 34 pairs. Source count 48. No independent physical execution. No added purchase eligibility.

## Primary review
The ledger is joined against the actual 81 original URLs, not the source names or a guessed list. 9 numeric-subset, 4 qualitative-subset, 6 blocked, 62 pending. Of 13 inspected subsets, 7 are from the previous pass. The three additional numeric primary sources cover Tech2wild Inkling, Nanbeige and Nex; same laboratory and possibly shared physical host. Raw logs/weights not fully verified. Qualitative new reviews: tfriedel lab, llama.cpp-multigpu README and Giles Thomas RTX3090 article (July 24, 2026). Five web endpoints and one GitHub endpoint were inaccessible on this pass; not silently assumed reviewed. A primary source is not fully qualified merely because its headline has numbers.

## Strata raw evidence
Six files, 247 out of 826 requests, mapped to exact source revision, raw blob SHA, README blob SHA and explicit sample indices or documented complete speed suite. MI50 and 4090 laptop (three files, 30 samples), RTX5070Ti baseline model arms (18), Qwen4 trunk40 (5) link to their own published aggregate or individual report row; verify actual prompt lengths, sample counts and numeric medians. 90 remaining RTX5070Ti A/B samples are labelled by original session and arm; 104 Xeon E5-2673 v3 samples by original quant/arm/round, with numeric context metadata recovered from original records. These 194 are metadata-only, not promoted. README aggregates and underlying requests are **one experiment**, not separate observations. The original 826 remain in staging. Previous approximate numeric overlaps retain their weaker status; no global fuzzy deletion. Other 58 files require exact binding; a shared folder is not enough.

MI50 32GB / i5-12400F: 36.0 / 34.0 / 33.5 decode at 4096 / 32768 / 128000 actual tokens; prefill 331.9 / 327.2 / 305.2. Experimental gfx906, 61.5GiB RAM, swap usage. Single recall probe is not full task quality.
4090 Laptop: at 128000 actual prompt, increasing allocation from 131072 to 262144 lowered decode 48.1 to 39.7; at 250000 actual tokens the latter gives 40.3 decode and 118.457s TTFT. Separate rebooted sessions, same laptop/model/build, no causal hardware claim.
5070 Ti: distinguish IQ2_XS/IQ3_XXS/IQ3_S and A/B sessions, don't mix samples. The 108-request file is not one homogeneous group. 18 baseline samples reconcile to six model/context cells.
Qwen4 trunk40: dual 5060Ti/3080, short 3937-token prompt: 173.91 decode at 8192 allocation, 39.39 at 131072 allocation (not filled); changes in expert residency, cache/configuration and other factors. Single requests, not causal or equal-quality results.

## New runtime measurements
SAGE thermal tables preserve board W, board J/token and hotspot, not wall energy. No task quality or electrical safety inference. Splash same-GGUF selected coding prompt comparisons on M5 Pro and M3 Max separated by host and engine/drafter; no VRAM capacity assigned to unified-memory GPU, no exact hash or independent validation. oMLX 0.8.4 release note captured by SHA256 of fetched body, with distinct single/aggregate metrics and target context labels (actual tokens unknown). No 0.8.3 cache/Hy4 measurement promotion yet.
Tech2wild examples: Inkling DSpark vs DFlash2 same-session six-prompt 135.5 -> 179.8 tok/s, six-user aggregate 598 -> 790; patches and draft changed jointly. Nanbeige dense 33B 66.2 single code, 354 aggregate six streams, quality score is author-specific. Nex 186 code decode, 1,867,521 token KV pool is allocation, not per-request context. These are author reports, not independent procurement tests.

## Reproduce
```sh
python3 scripts/community.py build
python3 scripts/snapshot_lock.py --db out/community.sqlite
python3 scripts/stage2.py
python3 -m unittest discover -s tests -v
```
Outputs: stage2_primary_ledger.csv, stage2_raw_file_ledger.csv, stage2_sample_bindings.csv, stage2_cross_source_candidates.csv, stage2_summary.json. The original normalized corpus and its SHA256 locks remain unchanged; one appended locked snapshot. Candidate cross-source identity groups are retained for manual review. No unqualified deduplication across unrelated tests sharing a URL or lab. The stage is **not complete**: remaining queue, raw-file bindings, source artifacts, cross-campaign identity and independent quality checks are outstanding. No hardware, budget or procurement decision.
