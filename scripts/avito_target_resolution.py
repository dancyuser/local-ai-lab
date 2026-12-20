"""Recover a single exact offer target without relabelling the search archive."""
import re


def category_for(target):
    if target.startswith(("e5-", "i7-")) or re.fullmatch(r"7[0-9a-z]{3}p?", target):
        return "cpu"
    if target.startswith(("lrdimm-", "rdimm-", "mta", "m393", "hma")):
        return "ram"
    from avito_price_audit import SSD_MODELS
    if target.startswith("kc3000-") or target in SSD_MODELS:
        return "ssd"
    if target.startswith(("v100-", "3060-", "3090-", "4060ti-", "5060ti-", "4000-ada")) or re.fullmatch(r"a\d{4}", target):
        return "gpu"
    if target.startswith(("jginyue-", "supermicro-", "huananzhi-", "msi-x99a-", "h11ssl", "h12ssl")) or target in {
        "szmz-x99s-d4-plus", "machinist-x99-pr8-h", "atermiter-v205", "krpa", "romed8", "mz32", "z10pa", "zx-du", "mr9d", "x99-f8",
    }:
        return "board"
    return None


def resolve(record):
    """A routing query or a CPU comparison in the description is not model evidence."""
    from avito_price_audit import exact_targets

    category = record.get("category")
    if (category in {"bundle", "accessory", "system"} or record.get("kit_hint")
            or record.get("risk_hint") or (record.get("offer_facts") or {}).get("contains_bundle")):
        return record
    title = record.get("model_title") or record.get("title") or ""
    models = exact_targets(title)
    if len(models) != 1:
        return record
    target = next(iter(models))
    resolved = category_for(target)
    if not resolved or category not in (None, "other", resolved):
        return record
    if target == record.get("target") and record.get("matched") and category == resolved:
        return record
    return dict(record, target=target, matched=True, category=resolved,
                original_target=record.get("target"), original_matched=record.get("matched"),
                original_category=category, target_basis="model_title" if record.get("model_title") else "title")
