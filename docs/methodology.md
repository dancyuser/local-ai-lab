# Methodology

Source status: primary_read, identified, screenshot_only, unresolved. Evidence grade: A+ own reproducible test; A primary documentation for a specific fact; B independent reproducible test; C community test; D seller/social claim; U unknown. Primary developer results are not independent. Source IDs remain stable. Deduplicate repeated screenshots and cross-posts; preserve all source IDs. Do not infer status ID for new screenshots.

Model registry: distinguish total/active/non-embedding parameters, exact artifact revision and checksum, quant, GPU weights, download, runtime peak VRAM, RAM, KV type, context and disk offload. GB decimal vs GiB binary. Null = unknown. Compatibility is hypothesis until tested. Speed records need model ID, artifact, GPU count/type, CPU/RAM, engine commit, drivers, quant, KV, context configured AND actually filled, batch, concurrency, decode, prefill, TTFT, wall W and repeats. Estimate separately from measured and seller claims. Benchmark quality requires same dataset version, harness, token budget and sampling; count useful answers and total time, including reasoning tokens. Never treat agent leaderboard as standalone model performance.

Tests: 512/4096/8192/32768/65536 input tokens; optional 128K/256K. 256/1024 output tokens; 1/2/4 concurrent; at least 3 repetitions. Use sanitized document QA, citation accuracy, coding and defensive security tasks only. Check prompt injection and isolate tools; no sensitive documents, secrets or third-party screenshots in public commits. Review code and dependencies before running external setup scripts.

Ingestion: extract source → identify primary release/paper/code → normalize → link IDs → assess hardware fit → record unknowns → update decision log and changelog. Do not copy copyrighted source content wholesale. Public repository stores facts and links, not raw user uploads. No automated ingestion configured yet.

## Long-context qualification (supersedes prior optional 256K ceiling)
See [ADR 0005](../decisions/0005-effective-context.md) and [profiles](../context/profiles.json). 256/512/1024Ki single-session targets, 32/128Ki controls. Record actual filled prompt, reserved reasoning/output, cache placement and end-to-end evidence quality, not just needle success or advertised window.
