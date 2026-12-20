"""Local, unverified search evidence. Never passed to Market Watch."""
from collections import Counter
from html import escape
import json
import re
from functools import lru_cache
import os
import sqlite3
from contextlib import closing

import avito_hourly as a
from avito_quality import normalize, BAD, SAFE_BOX, lines, models, CPU_CODE

NAMES = dict(gpu="Видеокарты", board="Платы", cpu="Процессоры", ram="ОЗУ",
             bundle="Комплекты", ssd="SSD", psu="Блоки питания", cooling="Охлаждение", case="Корпуса", accessory="Аксессуары и упаковка",
             system="Готовые системы", other="Требуется разбор")
AUX = re.compile(r"^(?:только |пустая )?(?:коробк[аи]|упаковка|кулер|радиатор|вентилятор|креплени|универсальное крепление|переходник|рамка|заглушка|кабель|водоблок|термопаст|стойка|блок питания|tpm\b|планка задн|ремонт\b|скальпирован)")
CPU = re.compile(r"\b(?:процессор\w*|cpu|xeon|зеон|epyc|ryzen|i[3579]\s*[- ]?\d{3,5}|e[357]-?\s*\d{4})")
BOARD = re.compile(r"материн\w* плат|материнк|мат[. ]+плат|\b(?:mb|motherboard|мать|матплата)\b")
RAM = re.compile(r"оперативн\w* памят|серверн\w* памят|модул\w* памят|\b(?:озу|rdimm|dimm|ram)\b")
PLATFORM = re.compile(r"\b(?:[xх]79|[xх]99|z[xх]\s*99|x1[012][a-z]{2}|h1[12][a-z]{2}|huananzhi|qiyida|machinist)")

@lru_cache(maxsize=8192)
def suggest(title):
    s=normalize(title).strip()
    if not re.search(r"коробк|упаковк|креплен|переходник|^(?:кабель|рамка|заглушка|запчасти|ремонт)",s):
        if re.search(r"^(?:(?:оригинальный|новый|модульный) )?(?:блок питания|бп\b)",s) and re.search(
                r"\b(?:850|1000|1200)\s*(?:w|вт)\b|\b(?:rm|hx|px)(?:850|1000|1200)[xig]?\b",s):
            return "psu"
        if re.search(r"^(?:башенный |новый )?кулер\b",s) and re.search(
                r"\b(?:для процессора|lga\s*2011|2011[- ]?3|sp3|ak620|nh-u14s)\b",s):
            return "cooling"
        if re.search(r"^(?:игровой )?корпус\b.*\be[ -]?atx\b",s):
            return "case"
    if AUX.search(s) or re.search(r"коробк\w* из под|^(?:райзер|riser|адаптер|термопроклад|шлейф|вентилятор)|набор.*кулер",s):
        return "accessory"
    if re.search(r"^(?:игровой пк|системный блок|компьютер\b|сервер |рабочая станция|ноутбук)",s):
        return "system"
    if re.search(r"^(?:видеокарт|графический процессор)",s):
        return "gpu"
    if RAM.search(s) and not BOARD.search(s) and not re.search(r"\+|комплект.*плат",s):
        return "ram"
    if (BOARD.search(s) or PLATFORM.search(s)) and (
            re.search(r"(?:с процессор|с процом|\+\s*(?:проц|cpu|xeon|озу|ddr)|комплект\b|набор\b)",s)
            or (CPU.search(s) and " для " not in s and "под " not in s)):
        return "bundle"
    if BOARD.search(s):
        return "board"
    if re.search(r"^(?:комплект|набор|связка|платформа)\b",s):
        return "bundle"
    if re.search(r"\b(?:rtx|gtx|geforce|quadro|tesla|видеокарт)",s):
        return "gpu"
    if CPU.search(s):
        return "cpu"
    if re.search(r"\b(?:hma\w{6,}|m393\w{5,}|mta\w{6,})",s):
        return "ram"
    if re.search(r"\bssd\b",s):
        return "ssd"
    if re.search(r"ddr[345]|ecc reg",s) and not PLATFORM.search(s):
        return "ram"
    if PLATFORM.search(s):
        return "board"
    return "other"


@lru_cache(maxsize=8192)
def preview(title,excerpt):
    """Routing evidence only. A partial snippet cannot establish a sale price."""
    text=normalize((title+"\n"+excerpt[:1500]).strip())
    risk=bool(BAD.search(SAFE_BOX.sub("",text)))
    kit=bool(re.search(r"продаю (?:вместе|комплектом)|цена за (?:комплект|все)|материн\w* плат\w*\s*\+|в комплекте (?:плата|процессор|xeon)",text))
    amounts=[]
    for _,label,amount in lines(excerpt[:1500]):
        items=models(label)|{m[0] for m in CPU_CODE.finditer(label)}
        if len(items)==1 and amount<=150000 and not BAD.search(label):
            amounts.append((next(iter(items)),amount))
    return risk,kit,tuple(dict.fromkeys(amounts))


@lru_cache(maxsize=8192)
def attributes(title,excerpt):
    """Local hints only. Keep module size, kit size and seller inventory separate."""
    text=normalize(title+"\n"+excerpt[:1500])
    clean=re.sub(r"(?<=\d)\s*гб\b"," gb",text)
    codes=[]
    for pat in (
        r"\b(?:rtx|gtx|quadro|tesla|radeon\s*rx|rx)\s*[- ]?\s*[a-z]?\d{2,4}(?:\s*(?:ti|super|xtx|xt))?\b",
        r"\b(?:xeon\s*)?[еe][357][- ]?\d{4}[aа]?\s*[vв][1-6]\b",
        r"\b(?:epyc\s*7[\dafk]\d\d[p]?|i[3579][ -]?\d{4,5}[a-z]{0,3}|ryzen\s*\d\s+\d{4}[a-z0-9]*)\b",
        r"\b(?:m39[13]|hma|mta|hmt|kvr|mzql|mzvl|skc3000|ssdp)[a-z0-9-]{5,35}\b",
        r"\b(?:x99|x79|h1[12]|x1[012])[- ]?[a-z][a-z0-9-]{1,16}(?:\.[0-9]+)?\b"):
        codes.extend(re.sub(r"\s+"," ",m[0]).upper() for m in re.finditer(pat,text))
    sizes=sorted({int(v) for v in re.findall(r"(?<![\d.,])([1-9]\d{0,3})\s*(?:gb|гб)\b",clean)})
    kits=[]
    for n,v in re.findall(r"(?<!\d)(\d{1,2})\s*[xх*×]\s*(\d{1,3})\s*gb\b",clean):
        if 1<int(n)<=32 and int(v)>0:
            kits.append(dict(modules=int(n),each_gb=int(v),total_gb=int(n)*int(v)))
    used=bool(re.search(r"\bб\s*/?\s*у\b|в использовании|сня[тл]\w* с|был[аи]? в эксплуатации",text))
    new=bool(re.search(r"\bнов(?:ый|ая|ое|ые)\b|не использовал\w*|не вскрывал\w*",text))
    state="неисправность" if re.search(r"неисправ|не\s*рабоч|на запчаст|артефакты|не работает",text) else (
        "б/у" if used and not new else "новое" if new and not used else None)
    unit=bool(re.search(r"за (?:1 |одну )?(?:шт|планк|модул|карт)|за единицу",text))
    whole=bool(re.search(r"за (?:весь )?(?:комплект|все|набор|пару)",text))
    quantity=a.quantity(dict(title=title,description=excerpt))
    return dict(models=list(dict.fromkeys(codes))[:20],memory_gb=sizes,sets=kits,condition=state,
                quantity=quantity,price_basis=("за штуку" if unit else "за комплект") if unit!=whole else None)


def build(db, *, catalog_only=False, now=None):
    from contextlib import nullcontext
    total=Counter()
    unknown=Counter()
    todo=Counter()
    present=Counter()
    samples={}
    hints=Counter()
    import avito_prices
    import avito_offer_types
    from avito_facets import inspect_offer
    import avito_catalog as catalog
    from avito_evidence import enrich
    from avito_target_resolution import resolve
    predict_offer=avito_offer_types.hints(a.HOME/"offer-model.json")
    if predict_offer is None:
        # A new checkout can still use explicit rules before training a model.
        predict_offer=avito_offer_types.classify
    intent_counts=Counter()
    annotate,save_prices=avito_prices.build(db)
    import avito_orientation as orientation
    comparison=[]
    metadata={}
    path=a.HOME/"preliminary.jsonl"
    tmp=path.with_suffix(f".{os.getpid()}.jsonl.tmp")
    with (nullcontext(None) if catalog_only else tmp.open("w",encoding="utf8")) as out:
        for r in db.execute("""SELECT i.*,q.origin,q.since,l.category,l.target,
                (SELECT json_extract(d.data,'$.description') FROM details d WHERE d.id=i.id
                    ORDER BY d.at DESC,d.run DESC LIMIT 1) offer_body,
                (SELECT json_extract(d.data,'$.currentPrice') FROM details d WHERE d.id=i.id
                    ORDER BY d.at DESC,d.run DESC LIMIT 1) card_price,
                (SELECT json_extract(d.data,'$.attributes') FROM details d WHERE d.id=i.id
                    ORDER BY d.at DESC,d.run DESC LIMIT 1) offer_attributes,
                (SELECT json_extract(d.data,'$.author') FROM details d WHERE d.id=i.id
                    ORDER BY d.at DESC,d.run DESC LIMIT 1) offer_author,
                (SELECT max(at) FROM details d WHERE d.id=i.id) detail_at,
                (SELECT json_extract(d.data,'$.published_at') FROM details d WHERE d.id=i.id
                    ORDER BY d.at DESC,d.run DESC LIMIT 1) published_at
                FROM qualified q JOIN inbox i USING(id) LEFT JOIN lanes l USING(id) ORDER BY i.rowid DESC"""):
            raw=json.loads(r["raw"])
            title=raw.get("title") or ""
            cat=suggest(title) if not r["matched"] else None
            if cat is None:
                cat=r["category"] or "other"
            if suggest(title) in ("accessory","system"):
                cat=suggest(title)
            risk,kit,amounts=preview(title,raw.get("excerpt") or "")
            if kit and not risk and cat not in ("accessory","system"):
                cat="bundle"
            hints.update(risk=int(risk),kit=int(kit),priced=int(bool(amounts)))
            extracted=attributes(title,raw.get("excerpt") or "")
            hints.update(k for k,v in extracted.items() if v)
            total[cat]+=1
            if not r["matched"]:
                unknown[cat]+=1
                samples.setdefault(cat,[])
                if len(samples[cat])<6:
                    samples[cat].append(title)
            pending=not r["checked"] or bool(r["failed"])
            todo[cat]+=int(pending)
            fields={k:raw.get(k) for k in ("title","price","url","rating","reviews","published","excerpt","delivery")}
            present.update(k for k,v in fields.items() if v is not None and v!="")
            fields.update(annotate(r,raw,risk,kit,amounts,pending,cat))
            if predict_offer:
                detailed=not pending and bool(r["offer_body"])
                body=r["offer_body"] if detailed else raw.get("excerpt") or ""
                offer=predict_offer(title,body)
                fields["offer_facts"]=inspect_offer(title,body)
                fields["offer_type"]=dict(offer,source="detail" if detailed else "search")
                intent_counts[offer["kind"]]+=1
            record=dict(id=r["id"],category=cat,query=r["source"],first_seen=r["since"],
                              target=r["target"],matched=bool(r["matched"]),
                              last_seen=r["at"],region=r["origin"],detail_at=r["detail_at"],published_at=r["published_at"],pending=pending,
                              provisional=True,attributes_hint=extracted,risk_hint=risk,kit_hint=kit,price_hints=amounts,**fields)
            record=resolve(enrich(record,r["offer_attributes"],r["offer_body"]))
            if not pending:
                from avito_observation_quality import conflict
                problem=conflict(record["last_price"],r["card_price"],title,r["offer_body"])
                if problem == "price":
                    record.update(card_price_conflict=True,attribute_conflict="цены в выдаче и карточке различаются")
                elif problem == "risk":
                    record.update(risk_hint=True,attribute_conflict="проверить состояние и подлинность")
            if out is not None:
                out.write(a.dump(record)+"\n")
            if not catalog_only and not pending and r["detail_at"]:
                metadata[r["id"]]=orientation.evidence(r["offer_body"],r["offer_attributes"],r["offer_author"])
            comparison.append(catalog.prepare(record,r["offer_body"],r["offer_attributes"]))
    if catalog_only:
        from avito_price_audit import compare
        from avito_builder import identify_extra, EXTRA_PATTERNS
        comparison = [identify_extra(r) for r in comparison]
        prices = compare(comparison, now or a.now(), extra_patterns=EXTRA_PATTERNS)
        return catalog.build(comparison, prices)
    tmp.replace(path)
    prices=save_prices(comparison)
    report=catalog.publish(comparison,prices,a.write)
    orientation.publish(comparison,report,metadata,a.write)
    from avito_configurations import report as configurations
    from avito_market_history import report as history
    configurations(a.HOME,a.write)
    history(db,a.write)
    rows="".join(f"<tr><td>{label}<td>{total[k]}<td>{todo[k]}<td>{unknown[k]}" for k,label in NAMES.items())
    examples="".join(f"<details><summary>{NAMES[k]}</summary><ul>"+ "".join(
        f"<li>{escape(title)}</li>" for title in titles)+"</ul></details>" for k,titles in samples.items())
    offer_summary=""
    if intent_counts:
        summary="".join(f"<tr><td>{label}<td>{intent_counts[k]}" for k,label in avito_offer_types.NAMES.items())
        offer_summary=("<h2>Типы предложений</h2><p>Подсказки по карточкам и выдаче. Не влияют на отбор. "
                       '<a href="offer-evaluation.html">Проверка на примерах</a></p><table>'+summary+"</table>")
    a.write("preliminary.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · предварительная сортировка</title>
    <style>body{{margin:4% auto;padding:0 4%;max-width:940px;font:16px/1.5 system-ui;color:#163855}}
    table{{width:100%;border-collapse:collapse}}th,td{{padding:9px;text-align:left}}th{{background:#164963;color:white}}
    tr:nth-child(even){{background:#eff5f6}}summary{{cursor:pointer;padding:8px}}</style>
    <h1>Предварительная сортировка</h1><a href="catalog.html">Каталог предложений</a> · <a href="search-prices.html">Цены за 24 часа</a> · <a href="comparable-prices.html">Сопоставимые предложения</a> · <a href="market-history.html">История рынка</a> · <a href="configurations.html">Подбор сборок</a><p>{a.now()} · {sum(total.values())} уникальных ID · {sum(todo.values())} в очереди.
    Категории по заголовку служат для очереди. Модель, состояние, комплект и цена за штуку требуют проверки.</p>
    <p>Есть рейтинг у {present['rating']}, число отзывов у {present['reviews']}, дата в выдаче у {present['published']},
    фрагмент описания у {present['excerpt']}. <a href="preliminary.jsonl">Все записи</a></p>
    <p>Признаки дефекта или подмены товара у {hints['risk']}, комплекта у {hints['kit']}.
    Отдельные цены с указанием модели в описании у {hints['priced']}. Это подсказки для проверки.</p>
    <p>Определены модели или артикулы у {hints['models']}, объёмы памяти у {hints['memory_gb']},
    состав наборов памяти у {hints['sets']}, состояние у {hints['condition']}, количество у {hints['quantity']},
    цена за штуку либо комплект у {hints['price_basis']}.</p>
    <p><a href="collector-health.html">Фильтры и ошибки чтения</a></p>
    <table><tr><th>Категория<th>Всего<th>В очереди<th>Без точного совпадения с запросом</tr>{rows}</table>
    {offer_summary}<h2>Примеры без точного совпадения</h2>{examples}</html>""")
    return dict(total=sum(total.values()),pending=sum(todo.values()),unmatched=sum(unknown.values()),
                suggestions=dict(unknown),hints=dict(hints),fields=dict(present))


if __name__=="__main__":
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True,timeout=30)) as live:
            live.backup(db,pages=256)
        db.row_factory=sqlite3.Row
        print(build(db))
