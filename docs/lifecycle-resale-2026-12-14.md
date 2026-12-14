# Lifecycle resale pilot — 2026-12-14

Previous 0.5.7 totals were gross known expenditures, not economic cost. Zero resale was a conservative cash scenario, not a conclusion that retired parts are worthless. This release retains historical gross numbers and separately calculates hypothetical net proceeds, then searches the same upgrade DAG again.

## Reproduce
```sh
python3 scripts/lifecycle_optimizer.py
python3 scripts/lifecycle_optimizer.py --monthly-savings 20000 --sale-delay 2
python3 scripts/lifecycle_optimizer.py --modeled-ac-upper 1000
python3 scripts/lifecycle_optimizer.py --base-id SP3-3060-PALIT-NV3 --budget 250000
```
The 30k monthly saving and one-month selling delay are example assumptions, not user income or commitment. Cash begins at initial budget, buys at upper historical cost before sale receipts, then waits for monthly contributions or delayed receipts. No borrowing, partial purchase, interest, operating expense, income or liquidity forecast. This is a fixed-path earliest cash schedule, not joint optimization of time and cost. SP3 can exceed the starting budget; report explicitly rejects initial affordability. No new market transaction evidence.

## Asset ledger and net proceeds
Historical acquisition quotes form the basis of GPU, RAM, SSD, board/CPU bundle and original case lots. For each edge compare GPU multisets; retire only removed GPU, RAM/storage replacements or platform bundles. No credit for retained components, tax, unpriced allowances, or terminal residual value. AV-164 board/CPU/RAM bundle has no defensible per-component price: when RAM alone replaced, keep old RAM for potential full bundle sale later; no partial credit. Only when all remaining bundle groups retire can modeled whole bundle be sold. This is conservative and conditional on retaining removed parts. No double credit. PSU, cooling allowances and meter are not liquidated. Acquisition basis is historical price, not current market value.

Net rates 0/50/70/85% uniform and differentiated GPU70/RAM60/SSD40/platform50/case35 are explicitly hypothetical net fractions after fees/delivery/etc; they are NOT empirical price declines or sale probabilities. No automatic age depreciation, no appraisal or profit above basis. Actual sales list remains empty. A future transaction registry should record exact SKU, acquisition and actual sale date, realized proceeds and costs, evidence, condition and age, not just asking prices.

## Optimize
DAG dynamic programming labels include platform/GPU/RAM/SSD state, remaining lot inventory and whether any Tier2 capacity state visited. This makes partial bundle ownership and different acquisition paths distinguishable, allows negative net transition cost, and avoids incorrectly reusing gross Dijkstra ordering. Objective net high known capital cost, then gross high, then replacements. Constrained via any Tier2 route is globally optimal only within the bounded graph and static rates; old cheapest Tier2 route is also repriced separately for exact comparison. Still no >2 GPU or verified compatibility/quality. All unknown future costs remain unpriced. A strict optional upper modeled AC filter rejects missing or above-ceiling scenario values; this is not a safety or real power certification. Default preserves prior conditional crossings for comparison; no cap applied to actual hardware. No full TCO (measured electricity, downtime and future prices missing). 
