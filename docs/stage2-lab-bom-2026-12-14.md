# Stage 2 follow-up / local lab pilot / BOM scenarios (2026-12-14)

Stage remains OPEN. Four additional pinned primary READMEs reviewed, with numeric facts retained as notes only (no independent runs or normalized source promotion). See primary-reviews-stage2.json. bnk native PCIe V100 is particularly relevant; do not equate to SXM2 or assume native FP8 support. 17 reviewed subsets, 6 blocked, 58 pending. Three additional 9-request Strata reports reconciled against exact README and existing normalized medians (2x MI50, single V100 32GB with 16GB host RAM, 2x5060 Ti). The dual 3060 file is metadata-only: variable generated token counts, missing staged TTFT. 10/64 files, 283/826 samples bound, 80 aggregate members, 203 metadata-only; no independent raw promotion. Remaining 54 files, 543 samples and cross-campaign identity review are outstanding.

## Local pilot
Run only against an already-running trusted loopback OpenAI-compatible endpoint. No downloads, remote requests, installs, credentials or GPU power changes. Compute hashes of the chosen model manifest/artifact and runtime configuration independently; the CLI records declared hashes, not verified files. Example:
```sh
python3 scripts/local_lab.py --model local-model --engine exact-build --artifact-sha256 <64-hex> --config-sha256 <64-hex> --repeats 3
```
Four synthetic Russian evidence tasks, strict exact-answer scoring, request hashes, streaming TTFT (first reasoning or answer delta), total latency, reported usage, and failures. Completion throughput is end-to-end client rate, not native decode. No output text retained. Missing cache/native metrics and wall energy stay null. No actual context stress, parallel requests, telemetry, inventory, restart controls or quality corpus yet. Mock tests are not physical benchmarks. Verify circuit before sustained load; no unattended stress.

## BOM
Run python3 scripts/bom_plan.py. Historical original observations unchanged. Current indexed Citilink NV3 1TB regular price 15990 RUB (club 15700 excluded); DNS exact page had no usable price. PCstonks white AIR 903 MAX dated Dec 6: 9099 RUB; not direct local stock. These are additional planning observations, not verified market records. Delivery, meter, misc, SP3 cooler/case and V100 duct/cable are explicit hypothetical ranges, not quotes. Original KC3000 vs NV3 boot-only sensitivity; NV3 endurance 320 TBW vs KC3000 800 TBW. SP3 case uses a separate allowance, not presumed Montech fit. MR9D and F8D bundle alternatives use historical seller observations; not endgame or purchase approval. No price for unknown mandatory items treated as zero. Circuit inspection or remediation is separate and unpriced; no full delivered checkout available.

Next: finish remaining primary and raw qualification; build real runtime fixture adapter and instrument existing machine, obtain verified full seller/retail quotes and exact board topology; only then select purchase or run predictive calibration.
