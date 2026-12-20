"""Same-platform upgrade economics for complete baskets from avito_builder."""
import re

BASE = {"gpu", "board", "cpu", "ram", "ssd", "psu", "cooler", "case"}


def _valid(config, dual, provisional=False):
    roles = BASE | ({"gpu2"} if dual else set())
    allowed = {"compatible", "unknown"} if provisional else {"compatible"}
    if config.get("status") not in allowed or set(config["parts"]) != roles:
        return False
    if not all(config["parts"].values()) or config.get("ram_gb", 0) < (128 if dual else 64):
        return False
    covered, ids, total = set(), set(), 0
    for lot in config["purchases"]:
        price, key = lot["price_rub"], lot.get("id")
        if not key or key in ids or type(price) is not int or price <= 0:
            return False
        if not lot["roles"] or covered.intersection(lot["roles"]) - {"ram"}:
            return False
        ids.add(key)
        covered.update(lot["roles"])
        total += price
    return covered == roles and total == config["total_rub"]


def _transition(start, target):
    # Reuse requires the same exact model. Match one existing GPU to one slot.
    old, new = start["parts"], target["parts"]
    if any(old[k] != new[k] for k in ("board", "cpu")):
        return None
    keep = {k for k in BASE - {"gpu"} if old[k] == new[k]}
    if start["ram_gb"] != target["ram_gb"]:
        keep.discard("ram")
    owned = {lot["id"] for lot in start["purchases"]}
    def modules(config):
        return {p["id"] for p in config["purchases"] if p["roles"] == ["ram"]}
    # The builder may extend the same prefix of single-DIMM offers.
    reused = set()
    if re.sub(r" \d+x", " ", old["ram"]) == re.sub(r" \d+x", " ", new["ram"]):
        reused = modules(start) & modules(target)
    costs = []
    for slot in ("gpu", "gpu2"):
        retained = keep | ({slot} if old["gpu"] == new[slot] else set())
        # A kit with any missing part costs its full price. Never buy an
        # already consumed listing twice even if its role has changed.
        needed = [p for p in target["purchases"]
                  if p["id"] not in reused and not retained.issuperset(p["roles"])]
        if not any(p["id"] in owned for p in needed):
            costs.append(sum(p["price_rub"] for p in needed))
    return min(costs, default=None)


def upgrade_report(builds, budget=100000, provisional=False):
    if type(budget) is not int or budget <= 0:
        raise ValueError("positive integer budget required")
    starts = [x for x in builds["tier1"] if _valid(x, False, provisional)]
    goals = [x for x in builds["tier2"] if _valid(x, True, provisional)]
    rows = []
    for ram in (128, 256):
        targets = [x for x in goals if x["ram_gb"] >= ram]
        direct = min((x["total_rub"] for x in targets), default=None)
        best = None
        for start in starts:
            first = start["total_rub"]
            if first > budget:
                continue
            for target in targets:
                extra = _transition(start, target)
                if extra is not None:
                    path = (first + extra, extra, first)
                    if best is None or path < best:
                        best = path
        total, extra, first = best or (None, None, None)
        rows.append(dict(ram_min_gb=ram, direct_rub=direct,
                         above_budget_rub=max(0, direct - budget) if direct else None,
                         start_rub=first, upgrade_rub=extra, cumulative_rub=total))
    report = dict(budget_rub=budget, thresholds=rows)
    if not provisional and any(x.get("status") == "unknown" for x in builds["tier2"]):
        report["unverified"] = upgrade_report(builds, budget, True)["thresholds"]
    return report


def upgrade_markdown(report):
    def money(n):
        return f"{n:,}".replace(",", " ") if n is not None else "—"

    lines = [
        "### Переход на две видеокарты",
        "",
        f"Стартовый бюджет {money(report['budget_rub'])} ₽. Все суммы в рублях.",
        "",
        "| ОЗУ от, ГБ | С нуля | Сверх бюджета | Tier 1 | Докупить | Всего поэтапно |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    headings = lines[-2:]
    for key in ("thresholds", "unverified"):
        if key == "unverified" and key in report:
            lines.extend(["", "**Сценарий с непроверенной совместимостью. Покупка требует проверки.**", "", *headings])
        for row in report.get(key, []):
            lines.append("| " + " | ".join(money(row[k]) for k in (
                "ram_min_gb", "direct_rub", "above_budget_rub", "start_rub",
                "upgrade_rub", "cumulative_rub")) + " |")
    lines += [
        "",
        "Прочерк означает, что среди проверенных вариантов нет подходящей полной сметы. "
        "Сравниваем минимальные затраты на комплектующие по текущему срезу. "
        "Поэтапно выбираем самый дешёвый суммарный путь с сохранением платы и процессора "
        "при старте в бюджете. Совпадающие модели считаем взаимозаменяемыми. "
        "Лоты оплачиваем целиком, без вычета перепродажи и без прогноза будущих цен. "
        "Порог отражает ёмкость системы. Ускорение ИИ требует отдельного замера.",
    ]
    return "\n".join(lines)
