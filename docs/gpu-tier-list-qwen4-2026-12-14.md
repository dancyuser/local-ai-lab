# Qwen4 GPU comparison — 2026-12-14
Source S251: Weights & Wonders, 16-page test sheet, tests 5–11 December 2026. Supplied PDF read in full; original public URL not accessible at review. No raw PDF committed. Author reports US used sales 6–13 December; these are not Russian prices. Benchmarks B26–B132 are external reports, not local measurements.

## Main table
| GPU | Author tier | Engine | Short decode / prefill | Window | Filled decode / prefill | Filled read min | llama.cpp short decode / prefill | llama.cpp filled decode / prefill | llama.cpp window |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| Tesla P100 16GB | C | Strata | 71.6 / 668 | 524288 | 29.9 / 395 | 21.4 | 43.1 / 416 | 17.2 / 104 | 253952 |
| GTX 1080 Ti 11GB | C | Strata | 66.6 / 810 | 524288 | 12.4 / 420 | 20.2 | 40.5 / 542 | 12.3 / 96 | 311296 |
| Tesla V100 16GB | S | Strata | 136.3 / 2187 | 1048576 | 33 / 1273 | 13.3 | 46.8 / 800 | 17.5 / 112 | 303104 |
| RTX 2070 8GB | C | Strata | 76.2 / 859 | 524288 | 40.1 / 683 | 12.4 | 32.9 / 577 | 10.4 / 146 | 286720 |
| RTX 2080 Ti 11GB | A | Strata | 91.6 / 1171 | 524288 | 8.3 / 722 | 11.7 | 31.1 / 680 | 19.5 / 108 | 270336 |
| GTX 1660 Super 6GB | F | Strata | 29.6 / 132 | 131072 | 23.1 / 128 | 16.5 | 23.6 / 149 | 18.3 / 60 | 106496 |
| RTX 3060 Ti 8GB | B | Strata | 78.3 / 1133 | 524288 | 38.9 / 798 | 10.6 | 37.9 / 793 | 12.1 / 242 | 294912 |
| RTX 3070 8GB | B | Strata | 76.9 / 1258 | 524288 | 4.8 / 243 | 34.8 | 37.9 / 913 | 15.1 / 268 | 278528 |
| RTX 3080 10GB | S | Strata | 110.8 / 1983 | 1048576 | 13.6 / 616 | 27.5 | 31.3 / 882 | 13.2 / 190 | 393216 |
| RTX 3060 12GB | A | Strata | 96.7 / 1430 | 1048576 | 39.1 / 738 | 23 | 66.7 / 1139 | 8.2 / 300 | 532480 |
| RTX 4060 8GB | B | Strata | 71.3 / 1267 | 524288 | 5.3 / 194 | 43.6 | 40.7 / 668 | 14.9 / 234 | 262144 |
| RTX 5060 8GB | A | Strata | 104 / 1790 | 524288 | 55.9 / 706 | 12 | 46 / 1023 | 15.7 / 330 | 286720 |
| RTX 5060 Ti 16GB | S | Basalt | 174.5 / 5026 | 917504 | 52.3 / 1242 | 11.9 | 82.2 / 774 | 45.5 / 541 | 131072 |

Rates are tok/s. Short means 32,768 configured tokens and 10,000-token prefill for the first 12 cards; RTX 5060 Ti uses 917,504 configured on Basalt and 131,072 on llama.cpp. Actual short decode input length unknown. Long prompt fills about 97%, checks three hidden codes. First 12 long runs use different launch settings with draft off; do not certify a simultaneous S tier at full context. 5060 Ti llama.cpp window is a practical speed-constrained limit, not proof of max feasible capacity. 2080 Ti 1M attempt failed 0/3. Basalt 800,141 and 889,519 fills both pass, with substantially different prefill and decode. Each GPU is tested in a different PC; RTX 3060 has 123GB reported RAM versus 32GB elsewhere, 5060 Ti link is Gen5 x8 and 3060 Gen4 x16. Model artifacts, versions, KV and speculative settings differ. No wall power, memory high-water marks, storage specification, prompt acceptance, useful-task success or multi-GPU tests. No RTX3090/4060 Ti 16GB test.

## Russian price scenarios (existing records; no fresh price validation)
Use short decode per 1000 RUB only as an illustrative whole-configuration rate divided by GPU asking price; not a controlled benchmark or full-system ROI. Exclude accessories and unverified mods; require complete delivered price and seller verification.
| Candidate | Russian references | Price scenario RUB | Short decode / 1000 RUB |
|---|---|---:|---:|
| P100 16GB | AV-219, AV-223 | 20000 | 3.58 |
| V100 16GB, native PCIe hypothetical only | AV-259 | 33999 | 4.01 |
| RTX3060 12GB | AV-241, AV-260 | 26500–34000 | 3.65–2.84 |
| RTX3060 12GB retail | RT-001 | 54999 | 1.76 |
| RTX3080 10GB | AV-351 | 42500 | 2.61 |
| RTX5060Ti 16GB retail | RT-013, RT-002 | 121270–124999 | 1.44–1.40 |
Native V100 package of the test is unspecified; mapping to native card offer is a scenario only. P100/V100 total cost excludes any needed cooling and installation. RTX3080 offer describes prior mining/server use. Older 20–21k 3060 observations remain optimistic, not verified. RTX5060Ti 75k prepaid preorder excluded; 89–91k price list unconfirmed. All figures historical and GPU-only.

## Project changes proposed (no purchasing approval)
- P0: baseline RTX3060 12GB, compare host RAM 64 vs 128GiB and actual fill 32/128/256/512/1024Ki; X99 single socket vs SP3. Keep 64GiB minimum target, 128GiB preferred only if useful-task tests justify; no automatic 256GiB requirement.
- P1: elevate native Tesla V100 16GB to qualification candidate, not primary hardware: verify SKU, supported driver/toolchain, safety of cooling/power, long-term runtime coverage and own power cap; do not assume SXM adapters equivalent. Keep legacy Pascal experimental.
- P1: RTX3080 10GB and 5060 8GB comparison under equal wall cap if available; prioritize measured full-context behavior, not headline tier. RTX5060Ti Basalt experiment separate from Strata and llama.cpp; test same GPU on Gen3 x8 vs Gen4/5 x8 (actual supported platform), storage and RAM effects; 3090 remains untested comparator.
- P0: record speed at actual filled context separately from short prompt; fixed model artifact/hash, KV, draft, same host, CPU/RAM channels and speed, PCIe link, cold/warm and repeated runs. Record time-to-first-token, recall/answer quality on sanitized Russian audit tasks, peak VRAM/RAM, I/O and wall W. 1M context remains target not production gate. No changes to accepted ADRs, budgets, market history or power caps.

