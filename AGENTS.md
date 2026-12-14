# Repository operating instructions

- Read [decision index](decisions/README.md), [ADR 0008](decisions/0008-tier2-first.md), [tiers](builds/tiers.json), [active backlog](docs/backlog.md) and [procurement policy](procurement/README.md).
- Tier 1: one GPU, <=100000 RUB all-in planning cap. Tier 2: exactly two GPUs, single socket, 128–256 GiB RAM, 2–4 TB SSD. Tier 3 optional after measured bottleneck; do not impose historical expansion gates.
- Canonical JSON and pinned snapshots; SQLite/reports derived. Unknown is null; asking is not realized price or verified checkout, aggregate VRAM not pooled memory, CI not physical qualification.
- Preserve provenance, failures and history. Public repository excludes private documents, raw seller descriptions, seller identifiers (including hashed identifiers), screenshots, chat contents and secrets; seller acceptance evidence stays local under current Market Watch contract.
- Permitted read-only acquisition; no bypass, purchases, seller contact, unsafe loads or unreviewed installers. Market intake changes require privacy/schema review.
- Work on a branch, submit PR; no merge or main write without separate authorization. Run policy, registry, snapshot lock and unit tests; report blocked checks.
- Issues are live backlog; research-status.json is a dated checkpoint. Close tasks with evidence, not just an implemented script.
