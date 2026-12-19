"""Explicit offline operations on private model versions. Never retrains."""
from contextlib import closing
import argparse
import json
import re
import sqlite3

import avito_learning as training


def blind_score(model, rows, labels):
    if (not rows or len(rows) != len(labels) or {r["id"] for r in rows} != set(labels)
            or not set(labels.values()) <= set(training.c.ot.NAMES)):
        raise ValueError("Incomplete blind sample or unknown labels")
    predictions = training.c.tr.check(rows, labels, model)
    return dict(model=training.fingerprint(model), total=len(rows),
                correct=sum(r["hit"] for r in predictions),
                raw_correct=sum(r["model"] == r["expected"] for r in predictions))


def restore(key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Expected a model digest")
    model = training.load("versions/" + key + ".json")
    if not model or training.fingerprint(model) != key:
        raise ValueError("Missing or altered model")
    training.c.ot.predict(model, "model check")
    active = training.c.ot.load_model(training.W.parent / "offer-model.json")
    if not active:
        raise ValueError("Current model unavailable")
    previous = training.archive(active)
    training.c.a.write("offer-model.json", training.c.a.dump(model))
    info = dict(at=training.c.a.now(), date=training.day(), status="restored",
                before=previous, active=key)
    training.save("status.json", info)
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--blind", action="store_true")
    command.add_argument("--restore", metavar="SHA256")
    args = parser.parse_args()
    if args.blind:
        active = training.c.ot.load_model(training.W.parent / "offer-model.json")
        if not active:
            parser.error("Missing active model")
        result = blind_score(active, training.load("blind.json"), training.load("blind-labels.json"))
    else:
        with closing(sqlite3.connect(training.W / "lock.sqlite", timeout=0)) as gate:
            gate.execute("BEGIN IMMEDIATE")
            result = restore(args.restore)
    print(json.dumps(result))
