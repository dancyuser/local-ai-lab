"""Conservative recognition of mixed component kits and explicit memory lots."""
import re

from avito_quality import normalize
from avito_offer_types import ACCESSORY, BOX, BUY, SERVICE, SYSTEM

BOARD = re.compile(r"\b(?:[xх]99|материн\w* плат|(?:asus|strix) maximus\b|материнк|мат\.? ?плат|плат[ауы]\b|мать\b|h1[12]ssl|romed8|krpa)")
CPU = re.compile(r"\b(?:проц(?:ессор\w*)?\b|cpu\b|xeon|epyc|[eе]5[- ]?\d{4}|(?:16|26)\d\d[аal]?\s*[vв][34]\b|i[357][- ]?\d{4})")
MEM = re.compile(r"\b(?:озу|памят|оператив|ram\b|rdimm|ddr[345]\s+(?:\d{1,2}\s*[xх×*]\s*)?\d+\s*(?:гб|gb)|\d+\s*(?:гб|gb)\s*ddr)")
COOL = re.compile(r"\b(?:кулл?ер|башня\b)")
KIT = re.compile(r"\b(?:комплект|набор|связка|комбо|лот)\b(?! (?:поставки|кабелей|коробка|документов|креплений|для доставки))")
JOIN = re.compile(r"\+\s*(?:мат|плат|мать|проц|[еe]5|xeon|epyc|i[357]|[xх]99|ddr|озу|памят|кул|[1-9]\d*\s*(?:gb|гб|[vв][34]))|\b(?:с|и|плюс) (?:установленным |двумя |2 )?(?:процессор|память|материн|xeon|озу|кулером)")
OPTION = re.compile(r"доплат|при желании|дополнительно|могу (?:отдать|добавить|предложить)|опционально|на выбор|отдельно можно|отдельно могу|отдельно прода")
SKU = re.compile(r"\b(\d{1,2})\s*[хx×*]\s*(4|8|16|32|64|128)\s*(?:гб|gb)\b")
UNIT = re.compile(r"\bза (?:1 |одну |один |каждую |каждый )?(?:шт|модул|планк|плашк|единиц|процессор)|\bпоштучно")
WHOLE = re.compile(r"\bза (?:весь |все )?(?:комплект|набор|лот|пару|все|об[ае]\b)|цена (?:только )?комплекта")
COUNT = re.compile(r"\b(\d{1,2}|две|два|три|четыре|восемь)\s*(?:модул|планк|плашк|шт\b|штук|процессор)")
WORDS = {"две":2,"два":2,"три":3,"четыре":4,"восемь":8}
PER_MODULE = re.compile(r"\b([2-9]|1[0-6]|две|два|три|четыре|восемь)\s*(?:модул|планк|плашк)\w* по (4|8|16|32|64|128)\s*(?:гб|gb)\b")
RAM_LAYOUT = re.compile(
    r"\b(?:ddr[345]|память|озу|ram)\s*[:=-]?\s*([1248]|16)\s*[xх×*]\s*(4|8|16|32|64|128)\b"
    r"(?!\s*(?:мгц|mhz|бит|pin|контакт|слот))")
OTHER_GOODS = re.compile(r"\b(?:также (?:есть|продаю|в наличии)|еще (?:есть|в продаже)|"
                         r"есть (?:еще |также )?в наличии (?:процессоры|платы|кулеры|другие|память)|"
                         r"можете изменить комплект|заменить процессор|добавить (?:башенный )?кулер)\b")


def normalize_kit(text):
    """Repair mixed-script Russian words, keeping Latin part numbers intact."""
    value = normalize(text).translate(str.maketrans("‐‑‒–—−","------"))
    value = re.sub(r"\bддр([345])\b",r"ddr\1",value)
    value = re.sub(r"\bgв\b|(?<=\d)gв\b", "gb", value)
    table = str.maketrans("aceopxykbtmh", "асеорхуквтмн")
    return re.sub(r"\b[а-яaceopxykbtmh]*[а-я][а-яaceopxykbtmh]*\b",
                  lambda m: m[0].translate(table), value)



CHIP = re.compile(r"(?<!\d)(?:(2)\s*[xх×*]\s*)?(?:[еe]5\s*[-‑–]?\s*)?((?:16|26)\d\d[alа]?)\s*[-‑–]?\s*[vв]([34])\b")
BOARD_MODEL = re.compile(r"\b[xх]99[ -]?(8[mм](?:[- ]f)?|qd[34]|ar9|pr9-h|v203|g667fo|b[49]|k9|rs9|d4m4|d4(?:[- ]v\d)?|tf|bd4|turbo(?: v\d+\.\d+)?|f[48]d?|titanium d4 plus|mr9[aа](?: pro max)?)\b(?![- ](?:plus|pro|max)\b|-)")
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



# Match sales prose separately from the part codes. A package contents claim
# requires the actual board and processor in one offer, without optional items.
BUNDLED = re.compile(
    r"\bматеринская плата [^.!?\n]{0,75}в комплекте с процессором\b|"
    r"\b(?:продам|продаю) материнскую плату [^.!?\n]{1,60} с (?:\d{1,2}-ядерным )?процессором (?:intel |xeon |e5\b)|"
    r"\bтолько (?:процессор и плата|плата и процессор)\b")
PRESENTED = re.compile(
    r"\b(?:продаю|продам|продается|в продаже|в наличии) (?:[\w,/-]+ ){0,5}(?:комплект|набор|связку)\b|"
    r"^(?:комплект\b|рабочий комплект\b|готовый комплект\b)|"
    r"\bрабочий комплект\b|\bкомплект (?:полностью )?рабочий\b|\bв комплект входит\b")
PRICE_ACTIONS = {
    "resolved":"Цена относится ко всему набору. Проверить наличие и состояние.",
    "unit":"Уточнить число единиц и стоимость при покупке всего набора.",
    "likely":"Продавец описывает один набор. Подтвердить, что сумма указана за него целиком.",
    "conflict":"Сумма в описании отличается от карточки. Запросить актуальную цену.",
    "options":"Есть варианты или доплаты. Запросить итог для выбранной конфигурации.",
    "separate":"Предлагаются отдельные позиции. Запросить стоимость совместной покупки.",
    "delivery":"Цена зависит от способа получения или оплаты. Уточнить сумму с доставкой.",
    "prepay":"Указана предоплата. Проверить условия и полную стоимость товара.",
    "composition":"Состав неоднозначен. Сверить модели и перечень включённых компонентов.",
    "quantity":"Уточнить число модулей и единицу расчёта перед сравнением цен.",
    "negotiable":"Цена договорная. Запросить итоговую сумму у продавца.",
    "missing":"Нет допустимой цены объявления. Запросить стоимость набора.",
    "unspecified":"Продавец не указал, за что взимается сумма. Подтвердить цену за весь состав.",
}


def price_issue(amount,basis,variants,warnings,text,parts):
    if not amount:
        return "missing"
    if basis=="lot" and not warnings:
        return "resolved"
    if basis=="unit":
        return "unit"
    if any(v["name"] in ("За весь комплект","Цена в описании") and v["price"]!=amount for v in variants):
        return "conflict"
    if re.search(r"цену предлагайте|цены договорные|за договорную цену",text):
        return "negotiable"
    if re.search(r"пред[о0]плат",text):
        return "prepay"
    if re.search(r"\b(?:по отдельности|по частям|продать отдельно|идет отдельно)",text):
        return "separate"
    if ("Сверить процентную надбавку" in warnings or
            any(v["name"] in ("Наличными","Безналичная оплата","Самовывоз","С доставкой","С доставкой, примерно") for v in variants)
            or re.search(r"(?:цена|стоимость).{0,24}(?:доставк|самовывоз|комисси)|на доставку цена|доставка .{0,12}\+\d+%",text)):
        return "delivery"
    if any(v["name"].startswith("Отдельно ·") for v in variants):
        return "separate"
    if variants or "Есть варианты состава или доплата" in warnings:
        return "options"
    if basis=="likely":
        return "likely"
    if len(parts)==1 or "Сверить количество и объём" in warnings or re.search(r"в наличии\s*[✅ ]*\d+ шт",text):
        return "quantity"
    if any(w.startswith(("Сверить","В описании")) for w in warnings) or re.search(r"наугад|не верно|возможно|осталась от комплекта",text):
        return "composition"
    return "unspecified"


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
                models={f"E5-{m[2].replace('а','a').upper()} v{m[3]}" for m in chips}
                if len(models)==1:
                    model=models.pop()
                    if any(m[1] for m in chips):
                        quantity=2
                elif models:
                    warnings.append("В описании несколько моделей CPU")
            modern=set(re.findall(r"\b(?:i[3579][ -]?\d{4,5}[kf]{0,2}|ryzen [3579] (?:pro )?\d{4}(?:xt|x|g)?)\b",text))
            if not model and len(modern)==1 and not re.search(r"\d{4}\w*/\d{4}",text):
                model=modern.pop().upper()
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
            if len(names)==1 or pairs:
                # Compare the seller's main description before compatibility notes.
                intro=re.split(r"подходит|совместим|не смешива|не будет|поддержка памяти|слоты памяти",text,maxsplit=1)[0]
                intro=intro.translate(str.maketrans("мір","mip"))
                kinds=set(re.findall(r"\b(l?rdimm)\b",intro))
                if len(kinds)==1:
                    model=((model or "")+" "+kinds.pop().upper()).strip()
                elif kinds:
                    warnings.append("Сверить тип модулей памяти")
            quantity=qty if len(names)==1 else None
            if len(pairs)==1 and (quantity is not None or len(names)>1):
                n,gb=next(iter(pairs))
                quantity=n
                model=((model or "")+f" {gb} ГБ за модуль").strip()
            elif not pairs and quantity and (per:=re.search(
                    r"\b(?:[кk]аждый модуль имеет объем|объем одного модуля|объем каждой плашки по)\s*(4|8|16|32|64|128)\s*(?:гб|gb)\b",
                    text.translate(str.maketrans("aceopxy","асеорху")))):
                model=((model or "")+f" {per[1]} ГБ за модуль").strip()
            elif not pairs and (included:=re.search(
                    r"ко всему этому идет (4|8|16|32|64|128) гигабайт\w* оперативной памяти",detail)):
                model=((model or "")+f" {included[1]} ГБ в комплекте").strip()
            elif not pairs:
                sizes=set(RAM_SIZE.findall(title))
                if len(sizes)==1 and not re.search(r"видео|ssd|m\.2|rtx|gtx",title):
                    model=((model or "")+" "+sizes.pop()+" ГБ в заголовке").strip()
        result.append(dict(name=name,model=model,quantity=quantity))
    return result


CONFIG_PRICE = re.compile(
    r"\s*(?:вариант\s*\d{1,2}\s*[:.)-]\s*)?(?:комплект\s+)?"
    r"(?:с\s+)?(?:озу\s+|память\s+)?(ddr[345]\s+)?"
    r"(?:([2-9]|1[0-6])\s*[хx×*]\s*)?(4|8|16|32|64|128|256|512)\s*(?:гб|gb)"
    r"(?:\s+(?:озу|памяти))?\s*(?:[-–—:=]|за)\s*" + RUB_AMOUNT.pattern + r"\s*[.!]?\s*")

TOTAL_LINE = re.compile(
    r"\s*(?:итого\s+)?(?:(?:цена|стоимость) (?:указана )?)?"
    r"(?:за (?:весь |этот )?(?:комплект|набор|лот)|все вместе|за все|весь комплект|комплект целиком)"
    r"\s*[:=–—-]\s*([1-9]\d{0,2} \d{3}|[1-9]\d{3,5})\s*[.!]?\s*")
TERM_LINE = re.compile(
    r"\s*(?:цена )?(с доставкой|самовывоз(?:ом)?|при самовывозе|наличными|без кулера|"
    r"за (?:1 |один |одну )?(?:модуль|штуку|планку|плашку)|за пару|за (?:весь )?(?:комплект|набор|лот))"
    r"\s*[:=–—-]?\s*" + RUB_AMOUNT.pattern + r"\s*[.!]?\s*")


def alternatives(text):
    """Extract only offers with explicit price context. Keep terms separate."""
    variants=[]
    for line in re.split(r"[\n;]|(?<=[.!?])\s+",text):
        if re.search(r"покупал|раньше|стоил|пример|аналог|обмен|цена от|не прода|вместо|продан",line):
            continue
        if plain:=TOTAL_LINE.fullmatch(line):
            price=int(plain[1].replace(" ",""))
            item=dict(name="За весь комплект",price=price,conditional=False)
            if 0<price<=150000 and item not in variants:
                variants.append(item)
            continue
        if term:=TERM_LINE.fullmatch(line):
            mode,value,currency=term.groups()
            price=int(value.replace(" ",""))*(1000 if currency in {"к","k"} else 1)
            if "самовывоз" in mode:
                label="Самовывоз"
            elif re.search(r"комплект|набор|лот",mode):
                label="За весь комплект"
            elif mode.startswith("за ") and mode!="за пару":
                label="За единицу"
            else:
                label=mode.capitalize()
            item=dict(name=label,price=price,conditional=label!="За весь комплект")
            if 0<price<=150000 and item not in variants:
                variants.append(item)
            continue
        if choice:=CONFIG_PRICE.fullmatch(line):
            generation,count,size,value,currency=choice.groups()
            price=int(value.replace(" ",""))*(1000 if currency in {"к","k"} else 1)
            if 0<price<=150000:
                label=(generation or "").upper()+(count+"×" if count else "")+size+" ГБ"
                option=dict(name="Вариант · "+label,price=price,conditional=True,
                            memory_gb=int(count or 1)*int(size),modules=int(count) if count else None)
                if option not in variants:
                    variants.append(option)
            continue
        if pricelist:=re.fullmatch(r"\s*\d{1,2}\) (.{2,65}) - (\d{3,5}) 💰\s*",line):
            variants.append(dict(name="Отдельно · "+pricelist[1],price=int(pricelist[2]),conditional=True))
            continue
        if split:=re.fullmatch(r"\s*(процессор|сжо)\s*[—-]\s*([\d ]{3,7})\s*₽\s*",line):
            value=int(split[2].replace(" ","") or "0")
            if 0<value<=150000:
                variants.append(dict(name="Отдельно "+split[1],price=value,conditional=True))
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
            elif len(amounts)==1 and re.fullmatch(r"\s*(?:весь )?комплект (?:отдам|продам) за\s*",before):
                label="За весь комплект"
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
            elif re.fullmatch(r"\s*(?:итого\s+)?(?:за весь комплект|весь комплект|все вместе|за все|стоимость комплекта)\s*[:=–—-]?\s*",before) and re.fullmatch(r"\s*[.!]?\s*",line[m.end():]):
                label="За весь комплект"
            elif re.search(r"цена за (?:весь )?(?:комплект|лот|все)\s*[:=–—-]?\s*$",before) or re.match(r"\s*за весь комплект",line[m.end():]):
                label="За весь комплект"
            if label:
                item=dict(name=label,price=amount,conditional=label!="За весь комплект" or bool(MODE.search(line)))
                if item not in variants:
                    variants.append(item)
    return variants


def classify(row, body, attributes):
    title = normalize_kit(row.get("title")).strip()
    facts = row.get("offer_facts") or {}
    intent = row.get("offer_type") or {}
    excluded = {"wanted","service","accessory","system","box","multi","parts","broken"}
    if (any(p.search(title) for p in (BOX, BUY, ACCESSORY, SYSTEM, SERVICE))
            or excluded.intersection((facts.get("composition"),intent.get("kind"),row.get("category")))
            or facts.get("condition") in ("broken","parts") or facts.get("defect")):
        return None
    text = normalize_kit(body)
    if re.search(r"под вос+тановление|под ремонт|на запчасти|неисправн|не работают (?:кнопки|слоты)|слоты [^.!\n]{0,25}не работают|(?:кулер|вентилятор)\w* не крут[ия]т",title+"\n"+text[:500]):
        return None
    lead = text[:650]
    prose=text.translate(str.maketrans("aceopxy","асеорху"))
    if not KIT.search(title) and not JOIN.search(title):
        if BOARD.search(title) and re.search(r"\bили комплект\b",lead) and not CPU.search(title):
            return None
        if (BOARD.search(title) and
                (re.search(r"процессоры, оперативная память и видеокарты в комплект не входят",prose)
                 or (re.search(r"для работы с процессорами|для использования с процессорами",prose)
                     and not re.search(r"в комплекте с процессором\b|в комплект входит",prose)))):
            return None
        if CPU.search(title) and re.search(r"в наличии так же (?:мат\. платы|другие процессоры)|также есть .{0,30}можно с кулером",prose):
            return None
        if len(set(re.findall(r"\bddr[2345]\b",title)))>=3 and text.count("✅")>=3:
            return None
    # Exclude optional upgrades and specification/compatibility prose from composition.
    evidence = []
    for s in (title, lead):
        s = OTHER_GOODS.split(s,1)[0]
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
    liquid=bool(CPU.search(head) and re.search(r"\+\s*сжо\b",head) or
                KIT.search(head) and re.search(r"[,/+]\s*сжо\b",head) and re.search(r"\bсжо\s*:",lead))
    listed=bool(re.search(r"[xх]99\w*[, ]+\d{4}[bв]?[vв][34]",head)
                and re.search(r"процессор (?:\w{5} )?[еe]5",lead) and "оперативная память" in lead)
    if listed:
        detail=lead
    installed=bool(BOARD.search(head) and re.search(
        r"\bна плате установлен процессор (?:intel|xeon|amd|epyc)\b", detail)
        and not re.search(r"без процессора|не входит|отдельно|для теста|для проверки", text))
    desktop_pair = bool(re.search(r"\b(?:[aаbвhнzx][35768]\d{2}[mмaа]?)\b",head)
                        and re.search(r"\b(?:ryzen [3579] \d{4}|i[3579][ -]?\d{4,5}|процессор)",head)
                        and (KIT.search(head) or "+" in head))
    explicit=build or dual or liquid or listed or installed or desktop_pair
    detail=re.sub(r"\bкулеp\b","кулер",detail).replace("опеpатив","оператив")
    detail_kit = KIT.search(detail) or JOIN.search(detail) or explicit or (
        JOIN.search(head) and re.search(r"\b(?:продам|продаю|продажа) (?:только )?комплектом\b", detail))
    parts = []
    if "доукомплектовать" in detail:
        detail=detail.split("доукомплектовать",1)[0]
    detail=re.sub(r"креплен\w* для (?:разных типов )?(?:процессорных )?кулл?ер\w*", "", detail)
    detail=re.sub(r"(?:максимальн\w* )?(?:частота|объем) памяти[^\n.!]*", "", detail)
    if re.search(r"без (?:самого )?кулл?ера|кулер (?:новый )?(?:если нужен|можно подобрать)",text):
        detail=re.sub(r"кулл?ер\w*","",detail)
    for pat,name in ((BOARD,"Плата"),(CPU,"Процессор"),(MEM,"Память"),(COOL,"Кулер")):
        if pat.search(head) or (detail_kit or KIT.search(head)) and pat.search(detail):
            parts.append(name)
    if (set(parts)>={"Плата","Процессор"} and "Память" not in parts
            and re.search(r"ко всему этому идет \d+ гигабайт\w* оперативной памяти",detail)):
        parts.append("Память")
    if desktop_pair:
        for role in ("Плата","Процессор"):
            if role not in parts:
                parts.append(role)
    if liquid or (KIT.search(head) and re.search(r"\+\s*сжо\b",detail)):
        parts.append("СЖО")
    if "Кулер" not in parts and re.search(r"комплектация[^.\n]{0,60}\bкулер\b",detail):
        parts.append("Кулер")
    if "Память" in parts and not MEM.search(head) and re.search(
            r"память:\s*ddr[345][ -]\d{4}\s+штатно",detail) and not RAM_SIZE.search(detail):
        parts.remove("Память")
    if listed and "Процессор" not in parts:
        parts.append("Процессор")
    if build and "видеокарта" in detail or "состав комплекта" in detail and re.search(
            r"^видеокарта\b",head) and re.search(r"\nвидеокарта\s+\w",detail):
        parts.append("Видеокарта")
    for role, token in (("БП",r"(?:бп|блок питания)"), ("SSD",r"ssd")):
        if re.search(r"\+\s*"+token+r"\b",head) or (KIT.search(head) and re.search(
                r"(?:^|[.,\n])\s*"+token+r"\s+(?:на )?\d+\s*(?:квт|вт|w|гб|gb|tb|тб)\b",detail)):
            parts.append(role)
    if dual and "две башни" in detail and "Кулер" not in parts:
        parts.append("Кулер")
    two_coolers=re.search(r"\b(?:два|2) (?:массивных )?(?:башенных )?кулера\b",text)
    if (KIT.search(head) and "Плата" in parts and "Процессор" in parts and "Кулер" not in parts
            and two_coolers
            and not re.search(r"без кулера|отдельно|доплат|можно (?:добавить|установить)",text)):
        parts.append("Кулер")
    if ("Память" not in parts and ("Плата" in parts or KIT.search(head) and CPU.search(head)) and
            re.search(r"\b\d+\s*(?:gb|гб)\b",head) and not re.search("rtx|gtx|видеокарт|ssd|nvme",head)):
        parts.append("Память")
    excluded_memory = re.search(r"памяти нет|без (?:оперативной )?(?:памяти|озу)\b|(?:память|озу) не входит", title+"\n"+lead)
    if excluded_memory and "Память" in parts:
        parts.remove("Память")
    if ("Память" in parts and re.search(r"поддержка оперативной памяти|под ddr4 память|тип памяти ddr4",main)
            and not RAM_SIZE.search(main) and not re.search(r"с памятью|и памятью|оперативная память",main)):
        parts.remove("Память")
    if "Кулер" not in parts and re.search(r"отдаю вместе с охлаждением|трубчатым охлаждением",detail):
        parts.append("Кулер")
    mixed = len(parts)>=2 and (KIT.search(main) or JOIN.search(main) or explicit)
    memory = bool(re.search(r"памят|озу|рам\b|ddr[345]|rdimm|ecc",head))
    pairs = {(int(n),int(v)) for n,v in SKU.findall(main) if int(n)>=2}
    pairs.update((int(n) if n.isdigit() else WORDS[n], int(v)) for n,v in PER_MODULE.findall(main))
    pairs.update((int(n), int(v)) for n,v in RAM_LAYOUT.findall(main))
    for total,n,gb in re.findall(r"\b(\d+)\s*(?:gb|гб)\s*\((\d{1,2})\s*[xх×*]\s*(\d+)\)",head):
        if int(n) in (2,4,8,16) and int(gb) in (4,8,16,32,64,128) and int(total)==int(n)*int(gb):
            pairs.add((int(n),int(gb)))
    pairs.update((int(n),int(v)) for v,n in re.findall(
        r"\b(4|8|16|32|64|128)\s*(?:gb|гб)\s*[хx×*]\s*([2-9]|1[0-6])\b",head))
    unit, whole = bool(UNIT.search(text+"\n"+title) or re.search(r"за 1шт\b",text)), bool(WHOLE.search(text+"\n"+title))
    warnings = []
    if row.get("card_price_conflict"):
        warnings.append("Сверить цены в выдаче и карточке")
    if excluded_memory and RAM_SIZE.search(head):
        warnings.append("Сверить исключение памяти из цены")
    qty = None
    # RAM sellers commonly mention compatible boards and processors.
    memory_only = memory and not explicit and not CPU.search(head) and not (BOARD.search(head) and (JOIN.search(head) or KIT.search(head))) and not re.search(r"материн|плат[аыу]\b|xeon|epyc|\bпроцессор|[еe]5[- ]?\d{4}|26\d\d[vв][34]",head)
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
        if memory_only and (bundle_count:=re.search(
                r"\bкомплект из (\d{1,2}) модулей\b",prose)):
            # A unit price and counts for the individual brands are not alternative kit sizes.
            declared=int(bundle_count[1])
            size=re.search(r"объем одного модуля (\d+) гб\b",prose)
            total=re.search(r"суммарный объем комплекта (\d+) гб\b",prose)
            if (2<=declared<=16 and size and total and not pairs
                    and declared*int(size[1])==int(total[1])):
                counts={declared}
        if memory_only and isinstance(attributes,str):
            count = re.search(r"количество модулей в комплекте:\s*(\d+)", normalize(attributes))
            if count:
                counts.add(int(count[1]))
        if not counts or max(counts)<2 or not (KIT.search(main) or whole or (pairs and (not unit or SKU.search(head) or re.search(r"продаются парой",text)))):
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
    if unit and any(v["name"]=="За единицу" and v["price"]!=amount for v in variants):
        warnings.append("Цена за единицу расходится с карточкой")
    if re.search(r"цена (?:указана )?за этот комплект\b", text):
        whole=True
    if re.search(r"(?:\+\s*\d+\s*%|доплат\w* \d+ ?%|комисси\w* \d+ ?%)",text):
        warnings.append("Сверить процентную надбавку")
    if re.search(r"можете изменить комплект|заменить процессор|добавить (?:башенный )?кулер",text):
        warnings.append("Есть варианты состава или доплата")
    if (pair:=re.search(
            r"\bцена (\d{1,2})тысяч торг \(≈(\d{3,5}) цена с доставкой\)",text)):
        variants.extend([dict(name="Цена с торгом",price=int(pair[1])*1000,conditional=True),
                         dict(name="С доставкой, примерно",price=int(pair[2]),conditional=True)])
    if SALE.search(text) and (price:=re.search(r"(?:^|\n)[💲 ]*цена:\s*(\d{3,6})\s*₽\s*(?:\n|$)",text)):
        if 0<int(price[1])<=150000:
            variants.append(dict(name="Цена в описании",price=int(price[1]),conditional=True))
    quoted={v["price"] for v in variants if v["name"]=="За весь комплект" and not v["conditional"]}
    if quoted=={amount} and not unit and not SPLIT.search(text):
        whole=True
    if len(pairs)>1 and len(parts)>1 and "Память" in parts:
        warnings.append("Сверить количество и объём")
    component_text=detail
    if parts==["Память"]:
        # DDR/RDIMM attributes are often listed only after "Характеристики".
        # Keep the compatibility section out of the product identity.
        component_text=re.split(r"подходит|совместим|не смешива|не будет|поддержка памяти|слоты памяти|для (?:плат|материн)",lead,maxsplit=1)[0]
    parts_detail=component_details(parts,head,component_text,qty,pairs,warnings)
    for part in parts_detail:
        if part["name"]=="Процессор" and re.search(r"\b(?:2\s*[xх×*]\s*(?:intel )?xeon|(?:два|2) процессора (?:intel )?xeon)\b",main):
            part["quantity"]=2
        if part["name"]=="Кулер" and two_coolers:
            part["quantity"]=2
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
    package=(set(parts)>={"Плата","Процессор"} and BUNDLED.search(text.replace(" c "," с ").replace("процессop","процессор")))
    if (package and not warnings and not variants and not separable and not unit
            and not re.search(r"в наличии|не прода|не входит|отдельно|если|возможно|могу(?! (?:направить|отправить) тесты| направить по запросу)|цен[ауы]|доплат|вместо|комисси|по желанию|можно|только при|раньше|покупал|\bили |совместим|без процессора|на выбор",prose)
            and not RUB_AMOUNT.search(text)):
        whole=True
    basis = "lot" if whole and not unit else "unit" if unit and not whole else "unknown"
    if (not whole and not unit and (SALE.search(text[:300]) or (len(parts)>1 and PRESENTED.search(text[:240]))) and not separable and not warnings
            and not variants and not RUB_AMOUNT.search(text)
            and not re.search(r"наугад|не верно|в наличии\s*[✅ ]*\d+ шт|вариант[ыа] комплекта|или [0-9]|добавить|отсутствует|пред[о0]плат|доукомплектовать",prose)
            and not re.search(r"\b(?:цена|стоимость|не прода|если|за \d)|вместо|не комплект",text)):
        basis="likely"
        warnings.append("Подтвердить цену всего набора")
    if whole and not unit:
        for line in text.splitlines():
            if (re.search(r"(?:за (?:весь |этот )?(?:комплект|набор|лот)|за все)\s*[:=–—-]?\s*\d",line)
                    and not TOTAL_LINE.fullmatch(line) and not RUB_AMOUNT.search(line)):
                warnings.append("Сверить сумму без обозначения валюты")
                break
        if re.search(r"\b(?:только самовывоз|при самовывозе|за наличные|без доставки|плюс комиссия|без комиссии не отправляю|минимальный заказ)\b", text):
            warnings.append("Сверить условия продажи комплекта")
        if re.search(r"\b(?:без (?:кулера|процессора|платы)|(?:плата|процессор|кулер) не входит)\b", text):
            warnings.append("Сверить исключённые компоненты")
        if any(int(m[1].replace(" ",""))*(1000 if m[2] in {"к","k"} else 1)!=amount
               for line in text.splitlines()
               if not re.search(r"на маркетплейсах|покупал за|раньше стоил",line)
               for m in RUB_AMOUNT.finditer(line)):
            warnings.append("Сверить суммы в описании")
        if re.search(r"\b(?:если (?:брать|купить|забрать)|цена от|не за (?:весь )?комплект|только при|по частям|на выбор)\b",text):
            warnings.append("Сверить условия продажи комплекта")
    if any(v["conditional"] for v in variants):
        warnings.append("Есть отдельные цены или условия оплаты")
    if quoted and quoted!={amount} and basis!="unit":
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
    issue=price_issue(amount,basis,variants,warnings,prose,parts)
    return dict(price_issue=issue,price_action=PRICE_ACTIONS[issue],reason=reason,components=parts,quantity=qty,price=amount,price_basis=basis,quoted_totals=sorted(quoted),
                parts=parts_detail,variants=variants,basis_reason=explanation,
                lot_price=amount if whole and not warnings else None,warnings=warnings,review_only=True)
