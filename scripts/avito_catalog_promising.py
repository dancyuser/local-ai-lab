"""Manual review only, after the caller checks freshness and seller eligibility."""
import re

from avito_price_audit import PATTERNS, avito_link, exact_targets, reason


def classify(row, decision):
    """Explain a single missing condition claim, never change the listing or price."""
    if decision != "condition_unconfirmed" or not row.get("matched"):
        return None
    facts = row.get("offer_facts") or {}
    target = row.get("target")
    title = row.get("model_title") or row.get("title") or ""
    if (facts.get("condition") != "unknown" or row.get("risk_hint") or facts.get("defect")
            or target not in PATTERNS or not avito_link(row.get("url"))
            or exact_targets(title) != {target}):
        return None
    # An extra GPU number may refer to a different chassis or a second model.
    if row.get("category") == "gpu" and len(set(re.findall(r"(?<!\d)[1-5]0[5-9]0(?!\d)",title))) > 1:
        return None
    # The normal gate checks condition before price and composition. Ensure no
    # other failure is hidden behind that first reason, without mutating inputs.
    probe = dict(row, offer_facts=dict(facts, condition="working"))
    if reason(probe, PATTERNS[target]) != "candidate":
        return None
    if facts.get("condition_claim") == "positive_description":
        return "Состояние описано положительно. Уточнить работоспособность и результаты проверки."
    return "Модель определена. Уточнить работоспособность и запросить проверку товара."
