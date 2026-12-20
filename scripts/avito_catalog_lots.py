"""Conservative recognition of mixed component kits and explicit memory lots."""
import re

from avito_quality import normalize
from avito_offer_types import ACCESSORY, BOX, BUY, SERVICE, SYSTEM

BOARD = re.compile(r"\b(?:[xх]99|материн\w* плат|(?:asus|strix) maximus\b|материнк|мат\.? ?плат|плат[ауы]\b|мать\b|h1[12]ssl|romed8|krpa)")
CPU = re.compile(r"\b(?:проц(?:ессор\w*)?\b|cpu\b|xeon|epyc|[eе]5[- ]?\d{4}|26\d\d\s*[vв][34]|i[357][- ]?\d{4})")
MEM = re.compile(r"\b(?:озу|памят|оператив|ram\b|rdimm|ddr[345]\s+(?:\d{1,2}\s*[xх×*]\s*)?\d+\s*(?:гб|gb)|\d+\s*(?:гб|gb)\s*ddr)")
COOL = re.compile(r"\b(?:кулл?ер|башня\b)")
KIT = re.compile(r"\b(?:комплект|набор|связка|комбо|лот)\b(?! (?:поставки|кабелей|коробка|документов|креплений|для доставки))")
JOIN = re.compile(r"\+\s*(?:мат|плат|мать|проц|[еe]5|xeon|epyc|i[357]|[xх]99|ddr|озу|памят|кул|[1-9]\d*\s*(?:gb|гб|[vв][34]))|\b(?:с|и|плюс) (?:установленным |двумя |2 )?(?:процессор|память|материн|xeon|озу|кулером)")
OPTION = re.compile(r"доплат|при желании|дополнительно|могу (?:отдать|добавить|предложить)|опционально|на выбор|отдельно можно|отдельно могу|отдельно прода")
SKU = re.compile(r"\b(\d{1,2})\s*[хx×*]\s*(4|8|16|32|64|128)\s*(?:гб|gb)\b")
UNIT = re.compile(r"\bза (?:1 |одну |один )?(?:шт|модул|планк|плашк|единиц|процессор)|\bпоштучно")
WHOLE = re.compile(r"\bза (?:весь |все )?(?:комплект|набор|лот|пару|все|об[ае]\b)|цена (?:только )?комплекта")
COUNT = re.compile(r"\b(\d{1,2}|две|два|четыре|восемь)\s*(?:модул|планк|плашк|шт\b|процессор)")
WORDS = {"две":2,"два":2,"четыре":4,"восемь":8}



CHIP = re.compile(r"(?<!\d)(?:(2)\s*[xх×*]\s*)?(?:[еe]5\s*[-‑–]?\s*)?((?:16|26)\d\d)\s*[vв]([34])\b")
BOARD_MODEL = re.compile(r"\b[xх]99[ -]?(8[mм](?:[- ]f)?|qd4|rs9|d4m4|d4(?:[- ]v\d)?|tf|bd4|turbo(?: v\d+\.\d+)?|f[48]d?|titanium d4 plus|mr9[aа](?: pro max)?)\b(?![- ](?:plus|pro|max)\b|-)")
RAM_SIZE = re.compile(r"(?<![\w.])(4|8|16|32|64|128|256|512)\s*(?:[gг][bбв])\b")
RUB_AMOUNT = re.compile(r"(?<![\w.,])([1-9]\d{0,2} \d{3}|[1-9]\d{2,5}|[1-9]\d{0,2}(?=\s*[кk]\b))\s*(руб(?:ля|лей)?\b|₽|[рpкk]\b)")
PRICE_FOR = re.compile(r"\bцена (?:указана )?за (\d{1,2})\s*(?:шт|планк|модул)")
EXTRA_COST = re.compile(r"доплата|плюс\s*\d|\+\s*\d{3,}\s*(?:р|₽)")
MODE = re.compile(r"самовывоз|[cс]амовывоз|наличн|терминал|при условии|с доставкой|без кулера")
TOGETHER = re.compile(r"\b(?:продаю|продам|продается|продажа) (?:все )?комплектом\b|"
                      r"\bкомплект продается целиком\b|\bвсе вместе[,]? ничего отдельно не продаю\b|"
                      r"\bкомплектом сразу проц \+ мать\b|\bпродаю [^.!?\n]{1,65} комплектом[.!]")
SALE = re.compile(r"\b(?:продаю|продам|продается|в продаже) (?:свой )?(?:комплект|набор|связку)\b")
SPLIT = re.compile(r"отдельно|по частям|по отдельности|в приоритете|желательно|предпочтительно|"
                   r"по договорной|договорн|цена от|цену предлагайте|в наличии \d+ шт|на выбор|не комплектом")
ADDON = re.compile(r"(добавить оперативной памяти ddr[345] \d+ ?gb|кулер \d+ медны\w* труб\w*|"
                   r"кольцо для крепления башни[^\n+]*|установка данного комплекта в ваш компьютер)"
                   r"\s*\+\s*(\d{3,5})\s*$")


def component_details(names, title, detail, qty, pairs, warnings):
    """Retain a single model only when unambiguous. Do not count slots as modules."""
    result=[]
    text=title+"\n"+detail
    for name in names:
        model=None
        quantity=None
        if name in ("Процессор","Процессоры"):
            if re.search(r"\b(?:[eе]5|[xх]99|[xх][eе][oо]n|процессор|cpu)",text):
                chips=list(CHIP.finditer(text))
                models={f"E5-{m[2]} v{m[3]}" for m in chips}
                if len(models)==1:
                    model=models.pop()
                    if any(m[1] for m in chips):
                        quantity=2
                elif models:
                    warnings.append("В описании несколько моделей CPU")
            if name=="Процессоры":
                quantity=qty
        elif name=="Плата":
            boards={m[1].translate(str.maketrans("ма","ma")).replace(" ","-").upper()
                    for m in BOARD_MODEL.finditer(text)}
            if len(boards)==1:
                model="X99-"+boards.pop()
            elif boards:
                warnings.append("Сверить модель платы")
        elif name=="Память":
            types={k.upper() for k in re.findall(r"\bddr[345]\b",text)}
            if len(types)==1:
                model=types.pop()
            elif len(types)>1:
                warnings.append("Сверить поколение памяти")
            quantity=qty if len(names)==1 else None
            if len(pairs)==1 and (quantity is not None or len(names)>1):
                n,gb=next(iter(pairs))
                quantity=n
                model=((model or "")+f" {gb} ГБ за модуль").strip()
            elif not pairs:
                sizes=set(RAM_SIZE.findall(title))
                if len(sizes)==1 and not re.search(r"видео|ssd|m\.2|rtx|gtx",title):
                    model=((model or "")+" "+sizes.pop()+" ГБ в заголовке").strip()
        result.append(dict(name=name,model=model,quantity=quantity))
    return result


def alternatives(text):
    """Extract only offers with explicit price context. Keep terms separate."""
    variants=[]
    for line in re.split(r"[\n;]|(?<=[.!?])\s+",text):
        if re.search(r"покупал|раньше|стоил|пример|аналог|обмен|цена от|не прода|вместо|продан",line):
            continue
        if extra:=ADDON.search(line):
            item=dict(name="Доплата · "+extra[1].strip(),price=int(extra[2]),conditional=True)
            if item not in variants:
                variants.append(item)
            continue
        amounts=list(RUB_AMOUNT.finditer(line))
        for m in amounts:
            before=line[:m.start()]
            if re.search(r"\w-$",before) or m[1].startswith("0"):
                continue
            amount=int(m[1].replace(" ",""))*(1000 if m[2] in {"к","k"} else 1)
            if not 0<amount<=150000:
                continue
            label=None
            if len(amounts)==1 and (config:=re.search(r"[cс]остав за цену \d[\d ]*[рp₽] на (ddr[345])",line)):
                label="Состав "+config[1].upper()
            elif re.search(r"новые кулеры, \d+ тепловые трубки [—-]\s*$",before):
                label="Дополнительно кулер"
            elif re.search(r"цена пары\s*$",before):
                label="За пару"
            elif len(amounts)==1 and EXTRA_COST.search(line) and re.search(r"(?:плюс|\+|доплата)\s*$",before):
                label="Доплата за кулер" if "кулер" in line and "корпус" not in line else "Доплата к базовой цене"
            elif re.search(r"кулер за\s*$",before):
                label="Отдельно кулер"
            elif re.search(r"(?:мать|плата) за\s*$",before):
                label="Отдельно плата"
            elif "цена без кулера" in before:
                label="Без кулера"
            elif re.search(r"корпус",line) and "если нужен" in line:
                label="Дополнительно корпус"
            elif len(amounts)==1 and re.search(r"\bцен[ау]|[cс]амовывоз",line) and MODE.search(line):
                if "безналич" in line or "терминал" in line:
                    label="Безналичная оплата"
                elif "наличн" in line:
                    label="Наличными"
                elif re.search("[cс]амовывоз",line):
                    label="Самовывоз"
                elif "с доставкой" in line:
                    label="С доставкой"
            elif re.search(r"цена за (?:весь )?(?:комплект|лот|все)\s*[:=–—-]?\s*$",before) or re.match(r"\s*за весь комплект",line[m.end():]):
                label="За весь комплект"
            if label:
                item=dict(name=label,price=amount,conditional=label!="За весь комплект" or bool(MODE.search(line)))
                if item not in variants:
                    variants.append(item)
    return variants


def classify(row, body, attributes):
    title = normalize(row.get("title")).strip()
    facts = row.get("offer_facts") or {}
    intent = row.get("offer_type") or {}
    excluded = {"wanted","service","accessory","system","box","multi","parts","broken"}
    if (any(p.search(title) for p in (BOX, BUY, ACCESSORY, SYSTEM, SERVICE))
            or excluded.intersection((facts.get("composition"),intent.get("kind"),row.get("category")))
            or facts.get("condition") in ("broken","parts") or facts.get("defect")):
        return None
    text = normalize(body)
    if re.search(r"под вос+тановление|под ремонт|на запчасти|неисправн",title+"\n"+text[:500]):
        return None
    lead = text[:650]
    # Exclude optional upgrades and specification/compatibility prose from composition.
    evidence = []
    for s in (title, lead):
        s = OPTION.split(s,1)[0]
        s = re.split(r"совместим|поддержива|для (?:процессор|материн|xeon)|под (?:процессор|xeon)|характеристики",s,maxsplit=1)[0]
        s = re.sub(r"\bбез (?:оперативной )?(?:памяти|озу|процессора|кулера|платы)\b","",s)
        evidence.append(s)
    head, detail = evidence
    main = head+"\n"+detail
    # Named components in an actual build, not a list of compatible sockets.
    build=bool(re.search(r"игровая сборка|^комплектующие для пк$",head)
               and BOARD.search(detail) and re.search(r"процессор (?:intel |amd )?(?:xeon|epyc|[еe]5)",detail))
    dual=bool(re.search(r"[xх]99 dual",head) and re.search(r"(?:^|[,;]\s*)два процессора xeon",detail))
    liquid=bool(CPU.search(head) and re.search(r"\+\s*сжо\b",head))
    listed=bool(re.search(r"[xх]99\w*[, ]+\d{4}[bв]?[vв][34]",head)
                and re.search(r"процессор (?:\w{5} )?[еe]5",lead) and "оперативная память" in lead)
    if listed:
        detail=lead
    explicit=build or dual or liquid or listed
    detail=re.sub(r"\bкулеp\b","кулер",detail).replace("опеpатив","оператив")
    detail_kit = KIT.search(detail) or JOIN.search(detail) or explicit
    parts = []
    if "доукомплектовать" in detail:
        detail=detail.split("доукомплектовать",1)[0]
    if re.search(r"без кулера|кулер (?:новый )?если нужен",text):
        detail=re.sub(r"кулер\w*","",detail)
    for pat,name in ((BOARD,"Плата"),(CPU,"Процессор"),(MEM,"Память"),(COOL,"Кулер")):
        if pat.search(head) or (detail_kit or KIT.search(head)) and pat.search(detail):
            parts.append(name)
    if liquid:
        parts.append("СЖО")
    if listed and "Процессор" not in parts:
        parts.append("Процессор")
    if build and "видеокарта" in detail:
        parts.append("Видеокарта")
    if dual and "две башни" in detail and "Кулер" not in parts:
        parts.append("Кулер")
    if ("Память" not in parts and "Плата" in parts and
            re.search(r"\b\d+\s*(?:gb|гб)\b",head) and not re.search("rtx|gtx|видеокарт",head)):
        parts.append("Память")
    if re.search(r"без (?:оперативной )?(?:памяти|озу)",main) and "Память" in parts:
        parts.remove("Память")
    mixed = len(parts)>=2 and (KIT.search(main) or JOIN.search(main) or explicit)
    memory = bool(re.search(r"памят|озу|рам\b|ddr[345]|rdimm|ecc",head))
    pairs = {(int(n),int(v)) for n,v in SKU.findall(main) if int(n)>=2}
    for total,n,gb in re.findall(r"\b(\d+)\s*(?:gb|гб)\s*\((\d{1,2})\s*[xх×*]\s*(\d+)\)",head):
        if int(n) in (2,4,8,16) and int(gb) in (4,8,16,32,64,128) and int(total)==int(n)*int(gb):
            pairs.add((int(n),int(gb)))
    pairs.update((int(n),int(v)) for v,n in re.findall(
        r"\b(4|8|16|32|64|128)\s*(?:gb|гб)\s*[хx×*]\s*([2-9]|1[0-6])\b",head))
    unit, whole = bool(UNIT.search(text+"\n"+title) or re.search(r"за 1шт\b",text)), bool(WHOLE.search(text+"\n"+title))
    warnings = []
    qty = None
    # RAM sellers commonly mention compatible boards and processors.
    memory_only = memory and not explicit and not (BOARD.search(head) and (JOIN.search(head) or KIT.search(head))) and not re.search(r"материн|плат[аыу]\b|xeon|epyc|\bпроцессор|[еe]5[- ]?\d{4}|26\d\d[vв][34]",head)
    if mixed and len(parts)==2 and set(parts)=={"Память","Процессор"} and not KIT.search(main) and not JOIN.search(head) and re.search(r"канал\w* с памятью|контроллер памяти",detail):
        return None
    if mixed and not memory_only:
        reason = "Комплект компонентов"
    elif memory_only or (CPU.search(head) and not BOARD.search(head)):
        counts = {int(v) if v.isdigit() else WORDS[v] for v in COUNT.findall(main)}
        counts.update(n for n,v in pairs)
        if memory_only:
            for line in main.splitlines():
                numbers=[int(v) if v.isdigit() else WORDS[v] for v in COUNT.findall(line)]
                if (len(numbers)==2 and " и " in line and all(n>0 for n in numbers)
                        and len(set(numbers))==1 and "по " not in line
                        and re.search(r"модул\w* \w+.* и .*модул",line)):
                    counts.discard(numbers[0])
                    counts.add(sum(numbers))
                    break
        if memory_only and isinstance(attributes,str):
            count = re.search(r"количество модулей в комплекте:\s*(\d+)", normalize(attributes))
            if count:
                counts.add(int(count[1]))
        if not counts or max(counts)<2 or not (KIT.search(main) or whole or (pairs and (not unit or SKU.search(head)))):
            return None
        if len(counts)==1 and len(pairs)<=1:
            qty = next(iter(counts))
        else:
            warnings.append("Сверить количество и объём")
        parts = ["Память" if memory_only else "Процессоры"]
        reason = "Набор модулей памяти" if memory_only else "Набор процессоров"
    else:
        return None
    amount = row.get("last_price")
    if type(amount) is not int or not 0 < amount <= 150000:
        amount = None
        warnings.append("Проверить цену объявления")
    if OPTION.search(text) or intent.get("options") or facts.get("price_basis")=="по позициям" or re.search(r"доукомплектовать|по отдельности",text):
        warnings.append("Есть варианты состава или доплата")
    if any(values and values != [amount] for values in (intent.get("prices"),facts.get("prices"),row.get("price_hints"))):
        warnings.append("Уточнить привязку цены")
    variants=alternatives(text)
    if SALE.search(text) and (price:=re.search(r"(?:^|\n)[💲 ]*цена:\s*(\d{3,6})\s*₽\s*(?:\n|$)",text)):
        if 0<int(price[1])<=150000:
            variants.append(dict(name="Цена в описании",price=int(price[1]),conditional=True))
    quoted={v["price"] for v in variants if v["name"]=="За весь комплект" and not v["conditional"]}
    parts_detail=component_details(parts,head,detail,qty,pairs,warnings)
    if dual:
        for part in parts_detail:
            if part["name"]=="Процессор" or part["name"]=="Кулер" and "две башни" in detail:
                part["quantity"]=2
    for m in PRICE_FOR.finditer(text):
        if qty and int(m[1])==qty:
            whole=True
    if (re.search(r"\b(?:продаю|продам|продается)\s+(?:только|строго)\s+комплектом\b|\bстрого одним лотом\b",text)
            and not re.search(r"отдельно|по частям|за пару|начин[а-я]+ от|цена от",text)):
        whole=True
    separable=SPLIT.search(text.replace("ничего отдельно не продаю",""))
    if TOGETHER.search(text) and not separable and not re.search(r"\bне прода|если|возможно|могу продать",text.replace("ничего отдельно не продаю","")):
        whole=True
    if re.search(r"цена за (?:материнскую )?плату и процессор|стоимость вместе с процессором",text) and set(parts)=={"Плата","Процессор"}:
        whole=True
    basis = "lot" if whole and not unit else "unit" if unit and not whole else "unknown"
    if (not whole and not unit and SALE.search(text[:300]) and not separable and not warnings
            and not variants and not re.search(r"\b(?:цена|стоимость|не прода|если|за \d)|вместо|не комплект",text)):
        basis="likely"
        warnings.append("Подтвердить цену всего набора")
    if any(v["conditional"] for v in variants):
        warnings.append("Есть отдельные цены или условия оплаты")
    if quoted and quoted!={amount}:
        warnings.append("Цена комплекта в описании отличается от цены объявления")
        basis="unknown"
    if re.search(r"\b(?:можно|могу продать) вместе с\b",text):
        warnings.append("Дополнительная комплектация по выбору")
    if re.search(r"пред[о0]плат",text):
        warnings.append("Проверить условия предоплаты")
    if unit:
        warnings.append("Возможна цена за единицу")
    if basis=="unknown":
        warnings.append("Уточнить цену всего комплекта")
    explanation={"unit":"Указана цена за единицу","lot":"Есть указание на весь набор",
                 "likely":"Продавец предлагает комплект, привязку цены нужно подтвердить",
                 "unknown":"Неясно, к чему относится цена объявления"}[basis]
    return dict(reason=reason,components=parts,quantity=qty,price=amount,price_basis=basis,quoted_totals=sorted(quoted),
                parts=parts_detail,variants=variants,basis_reason=explanation,
                lot_price=amount if whole and not warnings else None,warnings=warnings,review_only=True)
