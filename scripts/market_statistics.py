"""MW-02: descriptive asking-price statistics from a local validated scan archive.

No seller identities, no external requests, no confirmed sales or optimizer writes.
SKU keys are operator-normalized; review all output before any publication.
"""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from statistics import median
import json

import market_scan as scan
import market_watch as mw

WINDOWS = (7, 14, 30)
PERCENTILES = (10, 25, 50, 75, 90)
KEYS = ("target", "sku_key", "region", "condition", "quantity")
SCHEMA = 1


def quantile(values, percent):
    """Linear interpolation, inclusive endpoints (Hyndman-Fan type 7)."""
    ordered = sorted(values)
    if not ordered:
        return None
    if not 0 <= percent <= 100:
        raise ValueError("percentile outside [0,100]")
    pos = (len(ordered) - 1) * percent / 100
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo), 2)


def distribution(values, minimum):
    result = {"n": len(values), "sufficient_sample": len(values) >= minimum}
    result.update({f"p{p}": quantile(values, p) if len(values) >= minimum else None
                   for p in PERCENTILES})
    return result


def eligibility(row, now, policy):
    # A listing may have several exclusion reasons; counts are nonexclusive.
    reasons = []
    if row["identity"] != "exact":
        reasons.append("ambiguous_identity")
    if row["condition"] not in ("new", "used", "refurbished"):
        reasons.append("condition")
    if row["availability"] != "listed":
        reasons.append("not_listed")
    if mw.asking_total(row) is None or "price_basis_unknown" in row["flags"]:
        reasons.append("unknown_asking_price")
    if mw.HARD.intersection(row["flags"]):
        reasons.append("hard_risk")
    if "modified" in row["flags"]:
        reasons.append("modified")
    if "bundle_contents_unknown" in row["flags"]:
        reasons.append("ambiguous_bundle")
    if not timedelta(0) <= now - mw.utc(row["observed_at"]) <= timedelta(days=policy["baseline_days"]):
        reasons.append("stale")
    return reasons


def snapshot(cycles, policy, cutoff):
    """Use only completed cycles available by cutoff, no look-ahead."""
    result = scan.replay([c for c in cycles if mw.utc(c["finished_at"]) <= cutoff],
                         policy, cutoff)
    cohorts, excluded = defaultdict(dict), Counter()
    for lid, row in result["latest"].items():
        reasons = eligibility(row, cutoff, policy)
        if reasons:
            excluded.update(reasons)
        else:
            cohorts[mw.cohort(row)][lid] = row
    return result, cohorts, excluded


def group_stats(rows, minimum, first_seen, last_seen):
    ask = [mw.asking_total(r) for r in rows.values()]
    known_delivered = [mw.delivered(r) for r in rows.values() if mw.delivered(r) is not None]
    # Lower bound on observed span, not actual listing age or time-to-sale.
    spans = [(last_seen[lid] - first_seen[lid]).total_seconds() / 3600 for lid in rows]
    flags = Counter(f for r in rows.values() for f in r["flags"])
    return {"distinct_listings": len(rows),
            "asking_total_rub": distribution(ask, minimum),
            "delivered_total_rub": distribution(known_delivered, minimum),
            "unknown_delivered_count": len(rows) - len(known_delivered),
            "observed_span_hours": distribution(spans, minimum),
            "risk_flag_counts": dict(sorted(flags.items()))}


def price_change(current, prior, minimum):
    """Cross-section comparison and matched listing subset, separately."""
    c = distribution([mw.asking_total(r) for r in current.values()], minimum)
    p = distribution([mw.asking_total(r) for r in prior.values()], minimum)
    matched = set(current) & set(prior)
    changes = [100 * (mw.asking_total(current[i]) / mw.asking_total(prior[i]) - 1)
               for i in matched]
    return {"previous_asking_total_rub": p,
            "cross_section_median_change_pct": (
                round(100 * (c["p50"] / p["p50"] - 1), 2)
                if c["p50"] is not None and p["p50"] is not None else None),
            "matched_listings": len(matched),
            "matched_change_pct": distribution(changes, minimum)}


def build_report(raw_cycles, policy, as_of):
    # Validate complete archive before slicing; catch conflicting cycles even if
    # they would otherwise be excluded by a historical cutoff.
    cycles = [scan.validate_cycle(c, policy, as_of) for c in raw_cycles]
    result, current, excluded = snapshot(cycles, policy, as_of)
    first_seen = {}
    for event in result["events"]:
        first_seen.setdefault(mw.canonical(event["url"]), mw.utc(event["observed_at"]))
    previous = {d: snapshot(cycles, policy, as_of - timedelta(days=d))
                for d in WINDOWS}
    minimum = policy["min_distinct_comparables"]
    groups = []
    # Include disappeared historical cohorts without treating them as sold.
    keys = set(current)
    for _, prior, _ in previous.values():
        keys.update(prior)
    for key in sorted(keys):
        rows = current.get(key, {})
        record = dict(zip(KEYS, key))
        record.update(group_stats(rows, minimum, first_seen, result["last_seen"]))
        record["historical_comparisons"] = {
            str(d): price_change(rows, previous[d][1].get(key, {}), minimum)
            for d in WINDOWS}
        groups.append(record)
    coverage = {r["id"]: dict.fromkeys(scan.STATUSES, 0) for r in policy["targets"]}
    recent = [r for r in result["audit"]
              if as_of - timedelta(days=policy["baseline_days"]) <= r["finished_at"] <= as_of]
    for cycle in recent:
        for r in cycle["coverage"]:
            coverage[r["target"]][r["status"]] += 1
    return {"schema": SCHEMA, "as_of_utc": as_of.isoformat(),
            "policy_sha256": scan.digest(policy),
            "baseline_days": policy["baseline_days"], "minimum_distinct_listings": minimum,
            "cycles_total": len(result["audit"]), "cycles_recent": len(recent),
            "distinct_listings_total": len(result["latest"]),
            "eligible_distinct_listings": sum(len(r) for r in current.values()),
            "exclusions_nonexclusive": dict(sorted(excluded.items())),
            "coverage_recent": coverage, "cohorts": groups,
            "historical_cutoffs": {str(d): {
                "as_of_utc": (as_of - timedelta(days=d)).isoformat(),
                "cycles_total": len(previous[d][0]["audit"]),
                "eligible_distinct_listings": sum(len(r) for r in previous[d][1].values())}
                for d in WINDOWS},
            "scope": "observed asking prices, not verified stock or realized sales",
            "publication": "local_review_required",
            "purchase_ready": False, "optimizer_promotion": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    policy = mw.policy()
    mw.check_policy(policy)
    report = build_report(scan.read_archive(args.archive), policy, mw.utc(args.as_of))
    scan.write_once(args.out, report)
    print(json.dumps({"cohorts": len(report["cohorts"]),
                      "eligible": report["eligible_distinct_listings"],
                      "purchase_ready": False}))


if __name__ == "__main__":
    main()
