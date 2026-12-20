"""Offline workstation report from an isolated snapshot of the collector."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from statistics import median
import tempfile

import avito_market_history as history
import avito_observations
import station_compat, station_hybrid, station_kits, station_memory, station_pareto, station_quality

ROOT = Path(__file__).resolve().parents[1]


def classifier_digest():
    import avito_hourly
    path = avito_hourly.HOME/"offer-model.json"
    return sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def statistics(rows):
    sellers = defaultdict(list)
    fingerprints = {}
    prices = []
    for lid, price, author, city, title in rows:
        prices.append(price)
        if author:
            sellers[author].append(price)
        key = (author, city, title, price) if author else (lid,)
        fingerprints[key] = price
    covered = sum(map(len, sellers.values()))
    center = median(prices)
    mad = median(abs(x-center) for x in prices)
    return dict(n=len(prices), median=center, named=covered, names=len(sellers),
                largest_share=round(max(map(len,sellers.values()))/covered,3) if covered else None,
                by_name=median(median(v) for v in sellers.values()) if covered else None,
                dedup=median(fingerprints.values()), distinct=len(fingerprints),
                low_ids=sorted(lid for lid,p,*_ in rows if p < center-3*1.4826*mad)
                if len(prices)>=10 and mad else None)


def market(db):
    stamp = history.utc
    points = history.read_points(db)
    events = history.event_index(db)
    summary = history.summarize(points, versions=events[0])
    summary.pop("rows")
    latest = {}
    for lid, at, price in points:
        if lid and at and price is not None:
            t = stamp(at)
            latest[lid] = max(t, latest.get(lid, t))
    authors = defaultdict(set)
    excluded = set()
    for lid, at, data in db.execute("select id,at,data from seen"):
        item = json.loads(data or "{}")
        if not at or stamp(at) != latest.get(lid):
            continue
        if item.get("mixed") or item.get("seller_issue"):
            excluded.add(lid)
        name = item.get("author")
        if isinstance(name,str) and name.strip():
            authors[lid].add(" ".join(name.casefold().split()))
    matches = defaultdict(set)
    for lid, at, price, model, region, city, title in history.model_points(db, events=events):
        if lid not in excluded and at and stamp(at) == latest.get(lid):
            matches[lid].add((price,model,region,city,title))
    conflicts = {lid for lid,at,p in points if at and stamp(at) == latest.get(lid) and
                 lid in matches and p is not None and (len(matches[lid])!=1 or next(iter(matches[lid]))[0]!=p)}
    groups = defaultdict(list)
    for lid, values in matches.items():
        if lid in conflicts or len(values)!=1:
            continue
        price,model,region,city,title = next(iter(values))
        author = next(iter(authors[lid])) if len(authors[lid])==1 else None
        groups[model,region].append((lid,price,author,city,title))
    return dict(summary, last=max(latest.values()).isoformat() if latest else None,
                segments=[dict(model=m,region=r,**statistics(rows))
                          for (m,r),rows in sorted(groups.items())])


def budget_memory(group):
    """Cheapest qualifying basket per placement target, never combine baskets."""
    cache = {}
    offers = sorted(group["candidates"],key=lambda c: (c["rub"],c["id"]))
    for row in offers:
        devices = tuple(station_pareto.CAPACITIES.get(card) for card in row["gpu"])
        if not devices or None in devices or not row["ram_gib"]:
            continue
        key = (devices,row["ram_gib"])
        if key not in cache:
            cache[key] = {size: station_memory.cell(size,*key) for size in station_memory.MODELS}
    result = {}
    for budget in station_pareto.BUDGETS:
        targets = {}
        for row in offers:
            if row["rub"] > budget:
                break
            devices = tuple(station_pareto.CAPACITIES.get(card) for card in row["gpu"])
            for size,cell in cache.get((devices,row["ram_gib"]),{}).items():
                for mode,field in (("gpu","max_gpu_context"),("any","max_context")):
                    limit = cell[field]
                    if not limit:
                        continue
                    name = size+"_"+mode
                    if name not in targets or limit > targets[name]["tokens"]:
                        targets[name] = dict(tokens=limit,id=row["id"],rub=row["rub"],
                                             placement=mode if mode=="gpu" else cell["placement"])
        result[str(budget)] = targets
    return result


def report(path, *, now=None, archive=None):
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as source:
            source.backup(db,pages=256)
        db.row_factory = sqlite3.Row
        recovery = avito_observations.recover_from_archive(db, archive or path.with_name("classifier-input.sqlite"))
        replayed = avito_observations.backfill(db)
        replay = avito_observations.replay_status(db)
        replay["added"] = replayed
        when = now or datetime.now(timezone.utc)
        if when.tzinfo is None:
            raise ValueError("Snapshot time requires an offset")
        model = classifier_digest()
        pareto = station_pareto.report(db,now=when)
        if classifier_digest() != model:
            raise RuntimeError("Classifier changed during snapshot evaluation. Retry on a stable model.")
        for group in (pareto,pareto["reference"],pareto["mixed"]):
            group["context_by_budget"] = budget_memory(group)
        return dict(as_of=when.astimezone(timezone.utc).isoformat(), coverage=avito_observations.coverage_gaps(db),
                    recovery=recovery, replay=replay, classifier_sha256=model,
                    market=market(db), pareto=pareto, kits=station_kits.report(db),
                    memory=station_memory.report(), hybrid=station_hybrid.report(),
                    hardware=json.loads((ROOT/"datasets/station_hardware.json").read_text(encoding="utf-8-sig")),
                    compatibility=station_compat.report(), quality=station_quality.report())


def _price(value):
    return f"{value:,.0f}".replace(",", " ") if value is not None else "—"


def _table(lines, headers, rows):
    lines.extend(["", "| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)])
    for row in rows:
        parts = [str(v).replace("|", "\\|").replace("\n", " ") if v is not None else "—" for v in row]
        lines.append("| " + " | ".join(parts) + " |")
    lines.append("")


def _builds(lines, p):
    lines.extend(["## Конфигурации и бюджет",
                  f"Допущено предложений — {p['eligible']}. Полных корзин для проверки — {len(p['candidates'])}. "
                  "Каждая требует проверки цены, наличия, характеристик и совместимости перед покупкой."])
    roles = {"ram":"ОЗУ", "board":"плата", "cpu":"процессор", "psu":"блок питания",
             "cooler":"кулер", "case":"корпус", "ssd":"накопитель", "gpu":"видеокарта", "gpu2":"вторая видеокарта"}
    for tier in (1,2):
        missing = p[f"missing_tier{tier}"]
        if missing:
            lines.append(f"- Для Tier {tier} не хватает следующих позиций — " + ", ".join(roles.get(x,x) for x in missing) + ".")
    if p.get("coverage"):
        _table(lines, ["Компонент", "В выдаче", "Требуют повторного чтения", "Допущено"],
               [(roles.get(role,role), c["active"],c["reread"],c["admitted"]) for role,c in p["coverage"].items()])
    ref = p["reference"]
    def baskets(items):
        _table(lines, ["Корзина","Стоимость, ₽","GPU","VRAM всего, ГиБ","RAM, ГиБ","Совместимость"],
               [(x["id"],_price(x["rub"]),", ".join(x["gpu"]),x["vram_gib"],x["ram_gib"],
                 "не подтверждена" if x["compatibility"]=="unknown" else x["compatibility"]) for x in items])
    if p["candidates"]:
        baskets(p["candidates"])
    lines += ["### Архивные ориентиры", "",
              "Цены из прежних источников. БП RT-004 в реестре исключён из подтверждённого бюджета "
              "и используется только для оценки затрат. Доставка, сборка и измеритель не включены. "
              "Наличие и совместимость не подтверждены. Состав и источники приведены в JSON."]
    if ref["candidates"]:
        baskets(ref["candidates"])
    else:
        lines.append("Нет полных архивных корзин.")
    mixed = p["mixed"]
    lines += ["### Архивная основа с GPU и SSD из текущей выборки", "",
              "Замена только видеокарт и накопителя. Остальные цены архивные, проверить корзину целиком по текущим объявлениям пока нельзя."]
    if mixed["candidates"]:
        baskets(mixed["candidates"])
    else:
        lines.append("Нет подходящих сочетаний.")
    lines += ["### Фронт Парето", "", "Количество вариантов в пределах бюджета. "
              "При неполных данных пустая ячейка с прочерком означает, что сравнение невозможно. "
              "Сумма VRAM не гарантирует, что модель поместится."]
    def count(group, metric, budget):
        part = group[metric]
        return len(part["budgets"][budget]) if len(group["candidates"]) > len(part["missing"]) else None
    _table(lines, ["Бюджет, ₽", "Срез · цена и VRAM", "Срез · 12 критериев", "Архив · цена и VRAM",
                   "Архив · цена, суммарная и максимальная VRAM, RAM и TBW", "Смешанные · цена и VRAM"],
           [(_price(int(b)),count(p,"capacity",b),count(p,"full",b),count(ref,"capacity",b),
             count(ref,"resources",b),count(mixed,"capacity",b))
            for b in p["capacity"]["budgets"]])
    for label,group in [("Текущая выборка",p), ("Архив",ref), ("Смешанные",mixed)]:
        comparison = group.get("resources",group["capacity"])
        if not comparison["budgets"]["100000"]:
            lines.append(f"- {label} — нет базы до 100 000 ₽ для оценки доплаты.")
            continue
        for budget, delta in comparison["gains"].items():
            names = ", ".join(delta["new_ids"]) or "нет новых вариантов"
            lines.append(f"- {label}, {_price(int(budget))} ₽ — {names}.")
    lines.append("Для сравнения полезной производительности при доплате нужны измерения на сопоставимых системах.")
    lines += ["", "### Что меняет доплата", "",
              "Максимальный расчётный контекст в токенах по сетке Q4_est. В каждой ячейке указана также стоимость "
              "самой дешёвой корзины с таким результатом. Разные столбцы могут относиться к разным корзинам. "
              "Прочерк означает, что подходящего варианта в расчёте нет. Скорость и работоспособность не проверены."]
    def target(cell):
        return f"{_price(cell['tokens'])} · {_price(cell['rub'])} ₽" if cell else None
    _table(lines, ["Источник", "Лимит, ₽", "14B · GPU", "32B · GPU", "70B · с RAM", "120B · с RAM"],
           [(label,_price(int(b)),*(target(vals.get(k)) for k in ("14B_gpu","32B_gpu","70B_any","120B_any")))
            for label,group in [("Текущая выборка",p),("Архив",ref),("Смешанные",mixed)]
            if group["candidates"] for b,vals in group["context_by_budget"].items()
            if b in ("100000","110000","125000","150000")])


def render(data):
    m,p,k,h,q = (data[x] for x in ("market","pareto","kits","hardware","quality"))
    lines = ["# Локальная ИИ-станция", "",
             f"Расчёт на {data['as_of']}. Последняя цена в истории — {m['last'] or 'нет'}.",
             "", "## Качество данных", "",
             f"Объявлений с повторными ценовыми наблюдениями — {m['multiple_priced_times']}, с изменениями — {m['changed_listings']}. "
             f"Моментов с противоречивыми ценами исключено — {m['conflicting_times']}.",
             f"Изменений цены при том же заголовке — {m['price_changes_same_title']}, "
             f"при другом — {m['price_changes_changed_title']}, без сравнимых заголовков — {m['price_changes_unknown_title']}. "
             "Даже при одинаковом заголовке состав лота мог измениться."]
    g = data["coverage"]
    lines.append(f"Из архивной копии в расчёт возвращено страниц — {data['recovery']['verified']}, "
                 f"добавлено записей — {data['recovery']['added']}. Рабочая база не изменялась.")
    replay = data["replay"]
    lines.append(f"Проверено страниц с учётом сохранённых результатов разбора — {replay['checked_pages']}. "
                 f"При повторном разборе добавлено наблюдений — {replay['added']}. "
                 f"Требуют повтора — {replay['retry_pages']}, недоступны для повтора — {replay['unavailable_pages']}.")
    lines.extend([f"Подтверждённых посещений страниц — {g['verified_pages']}. Без подтверждения сохранности — {g['missing_pages']}. "
                  f"Строк до фильтрации по известным размерам — {g['missing_rows']}. "
                  f"Страниц неизвестного размера — {g['unknown_size_pages']}. Это не число пропущенных товаров.", ""])
    _builds(lines,p)
    lines += ["", "## Комплекты", "",
              f"В проходе {k['run']} комплектов — {k['kits']}, с указанием цены за весь лот — {k['whole']}, "
              f"с ценовым ориентиром по процессору — {k['with_reference']}."]
    window = k["history"]
    lines += [f"За семь дней по последнему наблюдению каждого объявления — {window['kits']} комплектов, "
              f"с ценой за весь лот — {window['whole']}. Оценка остальных частей по разности не является прямой ценой.",
              "", "## Расчёт памяти", "",
              "В ячейках указан контекст на GPU / максимальный с учётом RAM и способ размещения при максимуме. "
              "Q4_est, один поток, расчёт по сетке. Прочерк означает отсутствие подходящей точки сетки."]
    matrix = data["memory"]["matrix"]
    _table(lines, ["GPU / RAM, ГиБ"]+[x["model"] for x in matrix[0]["models"].values()],
           [["+".join(map(str,row["gpu_gib"]))+" / "+str(row["ram_gib"])] + [
               f"{x['max_gpu_context'] or '—'} / {x['max_context'] or '—'} {x['placement']}"
               for x in row["models"].values()] for row in matrix])
    lines += [f"Исследовано вариантов GPU — {len(h['gpus'])}, платформ — {len(h['platforms'])}. "
              f"Справочных плат — {len(data['compatibility']['boards'])}. Ревизию конкретного экземпляра надо сверить.",
              "", "## Гибридный инференс", "",
              f"Расчётных сценариев — {len(data['hybrid']['rows'])}. Ниже приведены внешние замеры. "
              "Настройки движков и длины контекста различаются. Перенос скоростей на другие сборки не выполнялся."]
    measurements = data["hybrid"]["external_measurements"]
    lines.append(f"Записей — {len(measurements)}, серий — {len({x['series'] for x in measurements})}. "
                 "В каждой серии несколько режимов могут относиться к одному стенду.")
    _table(lines, ["Режим и опыт", "CPU", "GPU стенда", "Модель", "Квантование", "Генерация, ток/с","Источник"],
           [(f"{x['mode']} · {x['run']}",x["cpu"],f"{x['gpu_count']} × {x['gpu']}" if x["gpu_count"] else None,
             x["model"],x["quant"], x["decode_tps"],f"[{i}]({x['source_url']}) · {x['evidence']}") for i,x in enumerate(measurements,1)])
    lines += ["## Качество локальных моделей","",
              f"Синтетических заданий — {q['cases']}. Оценка на целевой станции отсутствует."]
    runs = q["references"]
    if runs:
        lines.append("В каждой серии указано число точных ответов по повторам. Дополнительный столбец показывает "
                     "результат после удаления обрамления Markdown. Время до первого токена учитывает обработку входного "
                     "текста. Скорость относится к последующей генерации.")
        values = []
        for key, summary in runs.items():
            values.append((key, summary["model"], summary["station"], summary["attempted"],
                           ", ".join(map(str,summary["exact"])),", ".join(map(str,summary["unwrapped_exact"])),
                           ", ".join(map(str,summary["invalid"])),summary["ttft_ms"],
                           summary["decode_tps"],summary["peak_ram_mib"]))
        _table(lines, ["Режим", "Модель", "Стенд", "Задач за прогон", "Точно", "Без обрамления", "Без корректного JSON", "Первый токен, мс",
                       "Ток/с", "Пик, МиБ"],values)
        lines.append("Пропущенные задания не проверены. Этот тест помогает выявлять ошибки настроек "
                     "и сравнивать версии. Его недостаточно для оценки рабочих задач.")
    profiles = q.get("offer_profiles",[])
    if profiles:
        lines += ["", "### Классификация на синтетических примерах",
                  "Здесь показаны сохранённые прогоны. Текущую рабочую модель они не переоценивают."]
        _table(lines, ["Версия при тесте", "Примеры", "Верно без правил", "Верно с правилами",
                       "Ложный допуск без правил", "Ложный допуск с правилами","Правила совпадают с кодом"],
               [(x["role"],x["cases"],x["model"]["correct"],x["pipeline"]["correct"],
                 len(x["model"]["false_products"]),len(x["pipeline"]["false_products"]),
                 "да" if x.get("matches_current_code") else "нет") for x in profiles])
        matching = [x["role"] for x in profiles if x["model_sha256"] == data["classifier_sha256"]
                    and x["matches_current_code"]]
        lines.append("Совпадение файла и правил текущего классификатора с сохранёнными тестами — "
                     + (", ".join(matching) or "не подтверждено") + ".")
    lines += ["", "## Цены предложений, ₽", "",
              "Последняя записанная цена каждого ID с распознанной моделью. Актуальность и состояние товара требуют проверки. "
              "Имя относится к тому же моменту, что и цена. Одинаковые имена могут принадлежать разным продавцам. "
              "Для вероятных дублей должны совпасть имя, город, заголовок и цена."]
    _table(lines, ["Модель","Регион","ID","С именем / имён","По ID","По именам","Без вероятных дублей","Низкие цены, шт."],
           [(s["model"],s["region"],s["n"],f"{s['named']} / {s['names']}",_price(s["median"]),_price(s["by_name"]),
             _price(s["dedup"]),len(s["low_ids"]) if s["low_ids"] is not None else None) for s in m["segments"]])
    lines += ["Низкие цены ниже медианы более чем на 3 × 1,4826 × MAD при ≥10 ID и ненулевом MAD. "
              "ID для ручной проверки есть в локальном JSON. История не подтверждает продажи и оптимальный момент покупки."]
    return "\n".join(lines)+"\n"


def save(db_path, *, now=None, archive=None):
    data = report(db_path, now=now, archive=archive)
    for ext, body in [("json",json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)),("md",render(data))]:
        path = db_path.with_name("station-analysis."+ext)
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w",
                                          prefix=path.name+".", suffix=".tmp", delete=False)
        try:
            with tmp:
                tmp.write(body)
            os.replace(tmp.name,path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    save(history.DEFAULT)
