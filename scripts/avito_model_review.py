"""Explain non-comparable search results without assigning an automatic price group."""
import re

UNRESOLVED = "Сверить модель и соответствие поисковому запросу"
HARDWARE = re.compile(
    r"\b(?:[rg]tx\s*\d{4}(?:\s*(?:ti|super))?|i[3579][ -]?\d{4,5}[a-z]*|epyc\s*\d[a-z\d]\d\d[px]*|"
    r"e5[ -]?\d{4}(?:\s*v\d)?|threadripper\s*\d{4}\w*|7742qs|"
    r"(?:zx[ -]?)?x99(?:[ -]?(?:w|tf|p\d+|d[34]\s*m4|ds4|pr8-h|[he]\d*|qd4|m-a|turbo|dual|d4|v\d+|xd3|s d4 plus))?"
    r"|zx\s*99\s*(?:ev3|turbo)|x1[014]\w{2,6}-[a-z]+|b760m-a)\b", re.I)
PART = re.compile(r"\b(?:mta|hma|m3\d\d|ksm|ct\d|nt\d|mem-dr|snp|hx-ml|qum\d)[a-z0-9./-]{6,}\b",re.I)
MIXED = str.maketrans("авекмнорстухіё‑–","abekmhopctyxiё--")


CONFLICTS = {
    "board_chipset":"Не совпадает чипсет платы",
    "board_socket":"Не совпадает сокет платы",
    "board_variant":"Разные модели платы",
    "gpu_memory":"Не совпадает объём видеопамяти",
    "memory_capacity":"Указаны разные объёмы памяти · проверить размер одной планки",
    "memory_speed":"Указаны разные частоты памяти",
    "cpu_variant":"Разные модели процессора",
    "memory_type":"Разные типы модулей памяти",
    "memory_assortment":"Указано несколько производителей памяти",
}


def unresolved(row):
    return (row.get("model_review") or {}).get("from_unresolved",False) or row.get("reason")==UNRESOLVED


def audit(prior,current):
    """Keep the original cohort and count open decisions even when their wording changes."""
    rows=[]
    for lid,old in prior.items():
        if not unresolved(old):
            continue
        row=current[lid]
        review=row.get("model_review") or {}
        if row.get("tier") in ("lot","multi","excluded","archive","reread"):
            code=row["tier"]
        elif row.get("attribute_conflict"):
            code="conflict"
        elif row.get("matched") and row.get("target") not in (None,"other"):
            code="matched"
        else:
            code=review.get("code","pending")
        rows.append(dict(id=lid,title=row["title"],url=row.get("url"),query=row.get("query"),
                         result=code,target=row.get("target"),tier=row["tier"],reason=row["reason"],
                         evidence=review.get("evidence",[])))
    return rows


def explain(row,body,attributes):
    """Markers for human review. Never use a query, a mention or a SKU as proof of a match."""
    title=row.get("title") or ""
    head=title.casefold().translate(MIXED)
    lead=body[:550].casefold().replace("гб","gb").translate(MIXED)
    query=row.get("query") or ""
    evidence=[]
    def add(label,value):
        if value:
            evidence.append(label+" · "+value)
    def result(code,reason):
        return dict(code=code,reason=reason,evidence=evidence)
    for label,text in (("Заголовок",head),("Упоминания в описании",lead)):
        found=list(dict.fromkeys(m.group().upper() for p in (HARDWARE,PART) for m in p.finditer(text)))
        add(label,", ".join(found[:4]))
    props={}
    attributes=attributes.partition("Разместить похожее объявление")[0].replace("\r","")
    for key,value in re.findall(r"^(Модель|Производитель|Чипсет|Тип поддерживаемой памяти|Код производителя|Сокет|Форм-фактор|Объём одного модуля, гб|Тактовая частота, мгц)[ \t]*:?[ \t]*([^\r\n]{1,80})$",attributes,re.M|re.I):
        props[key.casefold()]=value.strip()
        add(key,value.strip())
    if row.get("attribute_conflict"):
        return result("conflict",CONFLICTS.get(row["attribute_conflict"],"Противоречие в характеристиках"))
    if re.search("под заказ",title,re.I):
        return result("order","Под заказ · уточнить наличие и окончательную цену")
    if row.get("category")=="board" or "x99" in head:
        # A generic X99 designation alone cannot resolve a conflicting socket or revision.
        model=props.get("модель","").casefold()
        socket=props.get("сокет","").casefold()
        versions=set(re.findall(r"\bv\s*(\d+\.\d+)",head+" "+lead[:110]+" "+model))
        if "x99" in head+lead[:110] and socket and re.match(r"am[25]|lga(?:1155|2011$)",socket):
            return result("conflict","Указана X99, но в характеристиках другой сокет · "+socket.upper())
        if "b760" in head and "x99" in model:
            return result("conflict","B760 в заголовке и X99 в характеристиках")
        if len(versions)>1:
            return result("conflict","Разные ревизии платы · "+" / ".join(sorted(versions)))
        if "ddr3" in head and "DDR4"==props.get("тип поддерживаемой памяти"):
            return result("conflict","DDR3 в заголовке и DDR4 в характеристиках платы")
    if re.search(r"петли |звуковая карта|регулятор напряжения|хешплата|плата hp 15|acer veriton|плата ноутбука|optane",title,re.I):
        return result("unrelated","Другой тип устройства · не сопоставлять с целевым компонентом")
    if re.search(r"\b8\s*(?:gb|гб)\b",title,re.I) and "ecc" in head and "ddr3" not in head and not re.search(r"\b(?:16|32)\s*(?:gb|гб)",title,re.I):
        return result("capacity","Модуль на 8 ГБ · не подтверждён целевой объём")
    if re.search(r"видеокарты rtx gtx|разные|разблокированные intel|по частям|процессоры intel|intel\. amd|ryzen intel|, opteron|1230v2|платы для ноутбуков|8gb 16gb|2023/2024|intel xeon gold|комплектующие для пк|кулер, bd-rom",title,re.I) or re.search(
            r"тип 1:.+тип 2:|gloway.+micron|несколько моделей|по остальным моделям|по частям|по отдельности",body,re.I|re.S):
        return result("range","Несколько позиций · требуется цена и наличие конкретной модели")
    if query=="x10" and re.search(r"x1[14]|x10sl",head):
        return result("platform","Другая серия платы или сокет вне целевой группы X10")
    if re.search(r"сборка|запчасти для пк|\+ сжо|x99xd3|\b2[хx]8\b",title,re.I) or re.search(
            r"два процессора|2[хx]8\s*=\s*16|два модуля|2 пл[аa]шки|30шт|с платой могу отдать",body,re.I):
        return result("quantity","Уточнить состав поставки и цену за один компонент")
    if query=="i7-x99" and re.search(r"i7[ -]?[34]\d{3}|3630qm|x79|e5[ -]?2640|i3[ -]?10105",head+" "+props.get("модель","").lower()):
        return result("platform","В запросе i7 для X99, в объявлении процессор другой платформы")
    if query=="3060-12" and re.search(r"\b(?:gtx\s*\d{4}|rtx\s*(?!3060\b)\d{4}|rtx\s*3060\s*ti)",head):
        return result("gpu","В запросе RTX 3060 12 ГБ · в заголовке другая версия видеокарты")
    if query.startswith("xeon-w") and re.search("e5",head):
        return result("platform","Xeon E5 вместо запрошенного Xeon W")
    if re.search(r"ddr[35]\b",head) and not re.search("x99",head):
        return result("generation","Другое поколение памяти · не сопоставлять с DDR4")
    if row.get("category")=="ram" and re.search(r"\b8\s*(?:gb|гб)\b",title,re.I):
        return result("capacity","Модуль на 8 ГБ · не подтверждён целевой объём")
    if "x99" in head or "zx 99" in head or (row.get("category")=="board" and "ddr4" not in head):
        return result("board","Плата · проверить маркировку и ревизию по фото перед сравнением цен")
    if row.get("category")=="ram" or "ddr4" in head or query.startswith(("rdimm","ecc-kit")):
        if query.endswith("-kit"):
            return result("quantity","В объявлении память · наличие остальных компонентов набора не подтверждено")
        if query.startswith("ecc-kit"):
            return result("quantity","Сверить ёмкость одной планки, число модулей и суммарную цену набора")
        return result("memory","Сверить артикул, тип модуля, частоту и объём с запросом "+query)
    if "7742qs" in head:
        return result("sample","Квалификационный образец QS · не объединять с серийной моделью")
    if HARDWARE.search(head):
        return result("variant","Обозначение вне сопоставимых групп · сверить модификацию с запросом "+query)
    return result("missing","Нет однозначной маркировки продаваемого товара · запросить фото этикетки")
