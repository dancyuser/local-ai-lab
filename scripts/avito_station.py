"""Public workstation decision report. No listing text or identifiers."""
from datetime import date, timedelta

from avito_ai_bench import benchmark_markdown
from avito_upgrade import upgrade_markdown, upgrade_report

BUDGET = 100000
ROLES = dict(board="плата", cpu="CPU", ram="ОЗУ", gpu="GPU", gpu2="вторая GPU",
             ssd="SSD", case="корпус", cooler="охлаждение", psu="БП")


def money(n):
    return f"{n:,.0f}".replace(",", " ") + " ₽"


def market(days):
    if not days or not days[-1]["groups"]:
        return "Нет сопоставимых групп за последний день."
    today = days[-1]
    yesterday = (date.fromisoformat(today["day"]) - timedelta(days=1)).isoformat()
    prev = {(g["model"], g["region"]): g["median"] for d in days if d["day"] == yesterday
            for g in d["groups"]}
    lines = ["| Модель | Регион | Объявлений | Медиана | За сутки | Проверять до |",
             "|---|---|---:|---:|---:|---:|"]
    for g in today["groups"]:
        key = g["model"], g["region"]
        delta = money(g["median"] - prev[key]) if key in prev else "—"
        threshold = money(g["q1"]) if g["count"] >= 5 and g["q1"] else "ждать данных"
        lines.append(f"| {key[0]} | {key[1]} | {g['count']} | {money(g['median'])} | {delta} | {threshold} |")
    lines += ["", "При пяти и более объявлениях в группе проверяем предложения до нижнего квартиля. "
              "Выше этого порога можно подождать, если покупка не срочная. "
              "Разность дневных медиан зависит от состава выборки и неполного дня. "
              "Перед покупкой проверьте состояние, объём, цену за штуку и доставку."]
    return "\n".join(lines)


def render(builds, history):
    days = history["days"]
    lines = ["# Станция для локального ИИ", "",
             f"Последний день наблюдений по Москве — {days[-1]['day'] if days else 'нет данных'}. "
             "[История цен](avito-price-history.json) включает архив. "
             "Продавцы запрашивают до 150 000 ₽ за лот в пределах фильтра. Доставка в смету не входит.",
             "", "## Что укладывается в 100 000 ₽", ""]
    complete = sorted(builds["tier1"], key=lambda x: x["total_rub"])
    verified = [x for x in complete if x["status"] == "compatible" and x["total_rub"] <= BUDGET]
    lines += [f"В расчёт вошло предложений — {builds['eligible']}. "
              "Минимум ОЗУ для старта — 64 ГБ. Учитываем до десяти самых дешёвых полных "
              "вариантов на каждом этапе. BIOS, монтаж, питание и охлаждение требуют отдельной проверки.", ""]
    if not verified:
        lines.append("Полная совместимая сборка в бюджете не подтверждена.")
    if complete:
        best = (verified or complete)[0]
        lines.append(("Расчёт по справочнику" if verified else "Вариант для проверки") +
                     f" — {money(best['total_rub'])}, ОЗУ {best['ram_gb']} ГБ.")
    for key, label in (("missing_tier1", "Tier 1"), ("missing_tier2", "Tier 2")):
        if builds[key]:
            lines.append("\nДля " + label + " нет подходящих предложений по позициям — " +
                         ", ".join(ROLES[k] for k in builds[key]) + ".")
    lines += ["", "## Цены и момент покупки", "", market(days), "",
              "## Модернизация и пороги бюджета", "", upgrade_markdown(upgrade_report(builds)), ""]
    for g in days[-1]["groups"] if days else []:
        if g["model"] in ("3060-12", "3090-24"):
            price = g["median"]
            diff = BUDGET - price
            lines.append(f"* {g['model']}, {g['region']}. Одна карта по медиане " +
                         (f"оставляет {money(diff)}" if diff >= 0 else f"превышает бюджет на {money(-diff)}") +
                         f". Две по той же цене — {money(2*price)} без остальных компонентов.")
    lines += ["", "## Производительность на других стендах", "",
              "Цифры ниже служат ориентирами для сравнения GPU. Увеличение объёма видеопамяти "
              "само по себе не гарантирует прироста токенов в секунду.", ""]
    for gpu, count in (("RTX 3060", 1), ("RTX 3090", 1), ("RTX 3090", 2)):
        lines += [benchmark_markdown(gpu, count), ""]
    return "\n".join(lines)


def station_markdown(db, history):
    from avito_builder import build_from_db
    return render(build_from_db(db), history)
