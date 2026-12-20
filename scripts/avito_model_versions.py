"""Explicit offline operations on private model versions. Never retrains."""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import argparse
import json
import sqlite3

import avito_learning as training


def blind_score(model, rows, labels):
    if (not rows or len(rows) != len(labels) or {r["id"] for r in rows} != set(labels)
            or not set(labels.values()) <= set(training.c.ot.NAMES)):
        raise ValueError("Incomplete blind sample or unknown labels")
    predictions = training.c.tr.check(rows, labels, model)
    return dict(model=training.fingerprint(model), total=len(rows),
                correct=sum(r["hit"] for r in predictions),
                false_products=sum(r["kind"]=="product" and r["expected"]!="product" for r in predictions),
                review=sum(r["kind"]=="unclear" for r in predictions),
                raw_correct=sum(r["model"] == r["expected"] for r in predictions))


def prospective(db, inventory, start, end, limit=40):
    """Freeze a deterministic, unscored batch. Use a copy of the collector DB."""
    if start.tzinfo is None or end.tzinfo is None or start>=end or limit<=0:
        raise ValueError("Expected a positive interval and sample size")
    first={}
    for table,column in (("inbox","at"),("seen","at"),("search_observations","at"),
                         ("details","at"),("offer_prices","at"),("qualified","since")):
        for i,at in db.execute(f"SELECT id,{column} FROM {table}"):
            t=datetime.fromisoformat(at.replace("Z","+00:00"))
            if t.tzinfo is None:
                raise ValueError("Missing observation offset")
            first[i]=min(t,first.get(i,t))
    # A newer version of the text after the closing time would leak the future.
    late=set()
    for table in ("details","inbox"):
        for i,at in db.execute(f"SELECT id,at FROM {table}"):
            if datetime.fromisoformat(at.replace("Z","+00:00"))>end:
                late.add(i)
    blocked={key for row in inventory for key in training.c.tr.split_keys(row)}
    eligible=(r for r in training.c.tr.samples(db) if r["full"] and r["id"] not in late
              and start<first[r["id"]]<=end)
    batch=[]
    for row in sorted(eligible,key=lambda r:sha256(r["id"].encode()).digest()):
        keys=set(training.c.tr.split_keys(row))
        if blocked.isdisjoint(keys):
            batch.append(row)
            blocked.update(keys)
            if len(batch)==limit:
                break
    return batch


def status():
    """Audit persisted evidence without fitting or replacing any model."""
    last=training.load("status.json",{})
    active=training.c.ot.load_model(training.W.parent/"offer-model.json")
    checks=dict(code=last.get("code")==training.code_key(),
                model=bool(active and last.get("active")==training.fingerprint(active)),
                controls=bool(last.get("controls") and last["controls"]==training.control_key()),
                scored=set(last.get("stats",{}))=={"original","fresh"} and all(
                    set(s.get("classes",{}))==set(training.c.ot.NAMES) for s in last["stats"].values()))
    try:
        checks["archived"]=bool(last.get("active") and training.archived(last["active"]))
    except (ValueError,TypeError,KeyError,IndexError):
        checks["archived"]=False
    return dict(date=last.get("date"),state=last.get("status"),checks=checks,
                current=all(checks.values()) and last.get("date")==training.day())


def restore(key):
    model = training.archived(key)
    active = training.c.ot.load_model(training.W.parent / "offer-model.json")
    previous = training.archive(active) if active else None
    if previous and previous!=key:
        training.save("blocked.json",sorted(set(training.load("blocked.json",[]))|{previous}))
    training.c.a.write("offer-model.json", training.c.a.dump(model))
    info = dict(at=training.c.a.now(), date=training.day(), status="restored",
                before=previous, active=key)
    training.save("status.json", info)
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--blind", action="store_true")
    command.add_argument("--status", action="store_true")
    command.add_argument("--restore", metavar="SHA256")
    args = parser.parse_args()
    if args.status:
        result=status()
    elif args.blind:
        active = training.c.ot.load_model(training.W.parent / "offer-model.json")
        if not active:
            parser.error("Missing active model")
        result = blind_score(active, training.load("blind.json"), training.load("blind-labels.json"))
    else:
        with closing(sqlite3.connect(training.W / "lock.sqlite", timeout=0)) as gate:
            gate.execute("BEGIN IMMEDIATE")
            result = restore(args.restore)
    print(json.dumps(result))
