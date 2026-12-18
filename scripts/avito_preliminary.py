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
             bundle="Комплекты", ssd="SSD", accessory="Аксессуары и упаковка",
             system="Готовые системы", other="Требуется разбор")
AUX = re.compile(r"^(?:только |пустая )?(?:коробк[аи]|упаковка|кулер|радиатор|вентилятор|креплени|универсальное крепление|переходник|рамка|заглушка|кабель|водоблок|термопаст|стойка|блок питания|tpm\b|планка задн|ремонт\b|скальпирован)")
CPU = re.compile(r"\b(?:процессор\w*|cpu|xeon|зеон|epyc|ryzen|i[3579]\s*[- ]?\d{3,5}|e[357]-?\s*\d{4})")
BOARD = re.compile(r"материн\w* плат|материнк|мат[. ]+плат|\b(?:mb|motherboard|мать|матплата)\b")
RAM = re.compile(r"оперативн\w* памят|серверн\w* памят|модул\w* памят|\b(?:озу|rdimm|dimm|ram)\b")
PLATFORM = re.compile(r"\b(?:[xх]79|[xх]99|z[xх]\s*99|x1[012][a-z]{2}|h1[12][a-z]{2}|huananzhi|qiyida|machinist)")

@lru_cache(maxsize=8192)
def suggest(title):
    s=normalize(title).strip()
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


def build(db):
    total=Counter()
    unknown=Counter()
    todo=Counter()
    present=Counter()
    samples={}
    hints=Counter()
    path=a.HOME/"preliminary.jsonl"
    tmp=path.with_suffix(f".{os.getpid()}.jsonl.tmp")
    with tmp.open("w",encoding="utf8") as out:
        for r in db.execute("""SELECT i.*,q.origin,q.since,l.category,
                (SELECT max(at) FROM details d WHERE d.id=i.id) detail_at,
                (SELECT json_extract(d.data,'$.published_at') FROM details d WHERE d.id=i.id
                    ORDER BY run DESC LIMIT 1) published_at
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
            out.write(a.dump(dict(id=r["id"],category=cat,query=r["source"],first_seen=r["since"],
                              last_seen=r["at"],region=r["origin"],detail_at=r["detail_at"],published_at=r["published_at"],pending=pending,
                              provisional=True,risk_hint=risk,kit_hint=kit,price_hints=amounts,**fields))+"\n")
    tmp.replace(path)
    rows="".join(f"<tr><td>{label}<td>{total[k]}<td>{todo[k]}<td>{unknown[k]}" for k,label in NAMES.items())
    examples="".join(f"<details><summary>{NAMES[k]}</summary><ul>"+ "".join(
        f"<li>{escape(title)}</li>" for title in titles)+"</ul></details>" for k,titles in samples.items())
    a.write("preliminary.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · предварительная сортировка</title>
    <style>body{{margin:4% auto;padding:0 4%;max-width:940px;font:16px/1.5 system-ui;color:#163855}}
    table{{width:100%;border-collapse:collapse}}th,td{{padding:9px;text-align:left}}th{{background:#164963;color:white}}
    tr:nth-child(even){{background:#eff5f6}}summary{{cursor:pointer;padding:8px}}</style>
    <h1>Предварительная сортировка</h1><p>{a.now()} · {sum(total.values())} уникальных ID · {sum(todo.values())} в очереди.
    Категории по заголовку служат для очереди. Модель, состояние, комплект и цена за штуку требуют проверки.</p>
    <p>Есть рейтинг у {present['rating']}, число отзывов у {present['reviews']}, дата в выдаче у {present['published']},
    фрагмент описания у {present['excerpt']}. <a href="preliminary.jsonl">Все записи</a></p>
    <p>Признаки дефекта или подмены товара у {hints['risk']}, комплекта у {hints['kit']}.
    Отдельные цены с указанием модели в описании у {hints['priced']}. Это подсказки для проверки.</p>
    <table><tr><th>Категория<th>Всего<th>В очереди<th>Без точного совпадения с запросом</tr>{rows}</table>
    <h2>Примеры без точного совпадения</h2>{examples}</html>""")
    return dict(total=sum(total.values()),pending=sum(todo.values()),unmatched=sum(unknown.values()),
                suggestions=dict(unknown),hints=dict(hints),fields=dict(present))


if __name__=="__main__":
    with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        print(build(db))
