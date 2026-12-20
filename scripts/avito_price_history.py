"""Daily anonymous aggregates of archived Avito asking prices, Moscow time."""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from statistics import median, quantiles

from avito_market_history import DEFAULT, model_points, read_points
from avito_price_audit import MODELS

MSK = timezone(timedelta(hours=3))
META = dict(schema="avito-daily-v1", timezone="UTC+03:00", currency="RUB",
            price_cap=150000, group_minimum=3)
COUNTS = ("listings", "new_listings", "observed_times", "priced_times", "conflicting_times",
          "priced_listings", "price_increases", "price_decreases", "unchanged")


def local_time(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing observation offset")
    return stamp.astimezone(MSK)


def public_history(db):
    """Deduplicate listing/time across tables. No raw fields leave this module."""
    own = not db.in_transaction
    if own:
        db.execute("BEGIN")
    try:
        points = read_points(db)
        from avito_observation_quality import rubles, unreliable
        blocked = set()
        card_prices = defaultdict(set)
        search_prices = defaultdict(set)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='search_observations'").fetchone():
            for lid,at,price in db.execute("SELECT id,at,price FROM search_observations"):
                search_prices[local_time(at).date().isoformat(), lid].add(price)
        if "data" in {r[1] for r in db.execute("PRAGMA table_info(details)")}:
            for lid,at,blob in db.execute("SELECT id,at,data FROM details"):
                data = json.loads(blob or "{}")
                key = (local_time(at).date().isoformat(), lid)
                if unreliable((data.get("currentTitle") or "")+"\n"+(data.get("description") or "")):
                    blocked.add(key)
                if data.get("currentPrice"):
                    card_prices[key].add(rubles(data["currentPrice"]))
        for key, prices in card_prices.items():
            if key in search_prices and search_prices[key] != prices:
                blocked.add(key)
        models = defaultdict(set)
        for lid, at, _, model, region, *_ in model_points(db):
            if lid and at:
                models[lid, local_time(at)].add((model, region))
    finally:
        if own:
            db.rollback()

    observations = defaultdict(set)
    quotes = set()
    for lid, at, price in points:
        if lid and at:
            key = local_time(at), lid
            prices = observations[key]
            if price is not None:
                quotes.add(key)
            if type(price) is int and 0 < price <= META["price_cap"]:
                prices.add(price)

    days = {}
    previous = {}
    seen = set()
    for (stamp, lid), prices in sorted(observations.items()):
        day = stamp.date().isoformat()
        if day not in days:
            days[day] = dict(day=day, **dict.fromkeys(COUNTS, 0))
            daily_ids = set()
            daily_prices = set()
            latest = {}
            days[day]["groups"] = latest
        row = days[day]
        row["observed_times"] += 1
        row["new_listings"] += lid not in seen
        seen.add(lid)
        daily_ids.add(lid)
        row["listings"] = len(daily_ids)
        # A newer ambiguous, conflicting or unrecognized price supersedes
        # the previous quote. Unpriced administrative events do not.
        if (stamp,lid) in quotes:
            latest.pop(lid, None)
        if len(prices) != 1:
            row["conflicting_times"] += len(prices) > 1
            continue
        row["priced_times"] += 1
        daily_prices.add(lid)
        row["priced_listings"] = len(daily_prices)
        price = next(iter(prices))
        if lid in previous:
            delta = price - previous[lid]
            row["price_increases" if delta > 0 else "price_decreases" if delta < 0 else "unchanged"] += 1
        previous[lid] = price
        match = models.get((lid, stamp))
        if match and len(match) == 1:
            latest[lid] = (next(iter(match)), price)
        # A conflicting search and card price must not become a buy signal.
        # Keep the observed series intact, including all real price changes.
        key = day, lid
        if key in blocked or (key in card_prices and card_prices[key] != {price}):
            latest.pop(lid, None)

    for row in days.values():
        groups = defaultdict(list)
        for key, price in row["groups"].values():
            groups[key].append(price)
        row["groups"] = []
        for (model, region), values in sorted(groups.items()):
            if len(values) < META["group_minimum"]:
                continue
            q1, _, q3 = quantiles(values, n=4, method="inclusive") if len(values) >= 4 else (None,) * 3
            row["groups"].append(dict(model=model, region=region, count=len(values),
                                      median=median(values), q1=q1, q3=q3))
    payload = dict(**META, days=list(days.values()))
    validate_history(payload)
    return payload


def validate_history(payload):
    """Reject unexpected fields, arbitrary text, malformed and inconsistent aggregates."""
    def check(valid):
        if not valid:
            raise ValueError("Invalid anonymous price history")

    check(type(payload) is dict and set(payload) == set(META) | {"days"})
    check(all(payload[k] == v for k, v in META.items()) and type(payload["days"]) is list)
    last = ""
    for row in payload["days"]:
        check(type(row) is dict and set(row) == set(COUNTS) | {"day", "groups"})
        day = row["day"]
        check(type(day) is str and day > last and date.fromisoformat(day).isoformat() == day)
        last = day
        check(all(type(row[k]) is int and 0 <= row[k] <= 999999999 for k in COUNTS))
        check(0 < row["listings"] <= row["observed_times"])
        check(row["new_listings"] <= row["listings"] and row["priced_listings"] <= row["listings"])
        check(row["priced_listings"] <= row["priced_times"] <= row["observed_times"] - row["conflicting_times"])
        check(sum(row[k] for k in COUNTS[-3:]) <= row["priced_times"])
        check(type(row["groups"]) is list)
        keys = set()
        total = 0
        for g in row["groups"]:
            check(type(g) is dict and set(g) == {"model", "region", "count", "median", "q1", "q3"})
            check(type(g["model"]) is str and g["model"] in MODELS and g["region"] in ("СПб", "Прочие города"))
            key = g["model"], g["region"]
            check(key not in keys and type(g["count"]) is int and g["count"] >= META["group_minimum"])
            keys.add(key)
            total += g["count"]
            values = [g["median"]]
            if g["count"] == 3:
                check(g["q1"] is None and g["q3"] is None)
            else:
                values = [g["q1"], *values, g["q3"]]
            check(all(type(v) in (float, int) and 1 <= v <= META["price_cap"] for v in values))
            check(values == sorted(values))
        check(total <= row["priced_listings"])


def build_history(db_path):
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.backup(db, pages=128)
        return public_history(db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_history(args.db)
    args.output.write_bytes((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode())
