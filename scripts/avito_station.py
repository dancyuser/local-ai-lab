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
    lines = ["Здесь цены из выдачи и карточек по точным названиям. До проверки описания возможны "
             "дефекты, варианты комплектации и цены за несколько штук. Эти группы не заменяют строгий отбор.", "",
             "| Модель | Регион | Объявлений | Медиана | За сутки | Проверять до |",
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


GPU_NAMES = {"3060-12":"RTX 3060", "3090-24":"RTX 3090", "4060ti-16":"RTX 4060 Ti",
             "5060ti-16":"RTX 5060 Ti", "a4000":"RTX A4000", "a4500":"RTX A4500", "a5000":"RTX A5000"}


def comparable_gpu(days):
    """Join only a single workload, precision, GPU count and attention mode."""
    import json
    from avito_ai_bench import EXTERNAL, CAPACITY, normalize
    scores = {}
    for i, line in enumerate(EXTERNAL.read_text(encoding="utf8").splitlines(),1):
        data = json.loads(line)["data"]
        if (data["model"] != "Llama 2 7B" or data["quant"] != "Q4_0"
                or data["engine"] != "llama.cpp CUDA" or data.get("flash_attention") is not True
                or len(data["gpus"]) != 1):
            continue
        gpu = data["gpus"][0]
        name = gpu["name"]
        if gpu["vram_gib"] != CAPACITY.get(normalize(name)):
            continue
        for m in data["metrics"]:
            if (m["metric"],m["unit"],m["workload"]) == ("decode","tok/s","tg128 FA=1"):
                scores[name] = (m["value"],i)
    rows = []
    for g in days[-1]["groups"] if days else []:
        name = GPU_NAMES.get(g["model"])
        if name not in scores:
            continue
        speed,i = scores[name]
        link = f"https://github.com/dancyuser/local-ai-lab/blob/codex/avito-hourly/benchmarks/affordable/measurements.jsonl#L{i}"
        price = g["median"]
        rows.append((price/speed, f"| {name} | {g['region']} | {g['count']} | {money(price)} | "
                     f"[{speed:.2f}]({link}) | {money(price/speed)} |"))
    if not rows:
        return "Нет групп с ценой и сопоставимым тестом за последний день."
    return "\n".join(["Одна GPU, Llama 2 7B Q4_0, llama.cpp CUDA, tg128 с Flash Attention. "
        "Медиану цены карты делим на скорость генерации. Меньше означает дешевле на этой нагрузке. "
        "Стенды и версии движка различаются. Стоимость остальных компонентов и энергии не учтена.",
        "", "| GPU | Регион | Объявлений | Медиана | ток/с | ₽ за ток/с |",
        "|---|---|---:|---:|---:|---:|", *[row for _,row in sorted(rows)]])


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
    if builds.get("quality"):
        q=builds["quality"]
        lines += ["", "## Качество свежих предложений", "",
                  f"Объявлений в выдаче — {q['active']}. В очереди на чтение или повторную обработку — {q['pending']}. "
                  f"Расхождений цены карточки и выдачи — {q['price_conflicts']}. "
                  "Такие объявления не участвуют в расчёте сборки.", "",
                  f"Комплектов в каталоге — {q['lots']}. С явной ценой всего набора — {q['resolved']}, "
                  f"с вариантами цен или условий — {q['variants']}. Группы могут пересекаться. "
                  f"В подбор допущено лотов с несколькими категориями компонентов — {q['admitted_lots']}."]
    lines += ["", "## Цена и скорость генерации", "", comparable_gpu(days), "",
              "## Цены и момент покупки", "", market(days), "",
              "## Модернизация и пороги бюджета", "", upgrade_markdown(upgrade_report(builds)), ""]
    for g in days[-1]["groups"] if days else []:
        if g["model"] in GPU_NAMES:
            price = g["median"]
            diff = BUDGET - price
            lines.append(f"* {g['model']}, {g['region']}. Одна карта по медиане " +
                         (f"оставляет {money(diff)}" if diff >= 0 else f"превышает бюджет на {money(-diff)}") +
                         f". Две по той же цене — {money(2*price)} без остальных компонентов.")
    lines += ["", "## Производительность на других стендах", "",
              "Цифры ниже служат ориентирами для сравнения GPU. Увеличение объёма видеопамяти "
              "само по себе не гарантирует прироста токенов в секунду.", ""]
    for gpu, count in (("RTX 3060", 1), ("RTX 4060 Ti", 1), ("RTX 5060 Ti", 1),
                       ("RTX A4000", 1), ("RTX A4500", 1), ("RTX A5000", 1), ("RTX 3090", 1),
                       ("RTX 3060", 2), ("RTX 4060 Ti", 2), ("RTX 5060 Ti", 2), ("RTX 3090", 2)):
        lines += [benchmark_markdown(gpu, count), ""]
    return "\n".join(lines)


def station_markdown(db, history):
    from avito_builder import build_from_db
    from avito_route_evidence import coverage_markdown
    return render(build_from_db(db), history) + "\n" + coverage_markdown(db) + "\n"
