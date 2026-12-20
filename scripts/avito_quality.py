"""Conservative offer extraction. Never inherit a catalogue's cover price."""
import re
import unicodedata


MODELS = {"3060-12": ("3060",12), "3090-24": ("3090",24),
          "4060ti-16": ("4060ti",16), "5060ti-16": ("5060ti",16)}
GPU = re.compile(r"(?<!\d)([2345]0[56789]0)\s*(ti|super|m(?![a-zа-я]))?", re.I)
RUB = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0]\d{3})+|\d{3,7})(?:[.,]00)?\s*(?:₽|руб(?:лей|ля)?\.?|р\.?(?![а-я])|rub\b)", re.I)
PLAIN = re.compile(r"(?:[-—–:=]|цена)\s*(\d{1,3} \d{3}|\d{4,6})\s*$")
BAD = re.compile(r"только (?:оригинальная )?(?:короб|упаков)|пуст\w* (?:короб|упаков)|"
                 r"(?:коробк\w*|упаковк\w*) (?:от |из-под |без (?:видео)?карт)|без видеокарты|"
                 r"прода\w* (?:только )?(?:коробк|упаков)|видеокарт[аы] (?:не продается|нет)|"
                 r"на запчаст|не\s*рабоч|неисправ|не работает|под ремонт|нет изображения|артефакты|муляж|разборка|"
                 r"только (?:кулер|вентилятор|радиатор)|(?:вентилятор|радиатор|охлаждение|термопрокладки) для")
PART = re.compile(r"коробк|упаковк|кулер|радиатор|вентилятор|бекплейт|бэкплейт|кожух|термопроклад|наклейк|ремонт|охлаждени|аренд|куплю|переходник|макет")
RISK = re.compile(r"предоплат|залог|бронь за|на заказ|под заказ|цена от |цена за комплект|оптова[яй] цена|за все сразу")
SAFE_BOX = re.compile(r"(?:в|с|без) (?:родн\w* |оригинальн\w* |заводск\w* )?(?:коробк|упаковк)\w*|коробка в комплекте")


def normalize(value):
    s = unicodedata.normalize("NFKC", value or "").lower().replace("ё","е")
    s = re.sub(r"[\u200b-\u200f\ufeff]", "", s)
    s = re.sub(r"(?<=[а-я])[aceopxykbt]|[aceopxykbt](?=[а-я])",
               lambda m:m[0].translate(str.maketrans("aceopxykbt","асеорхуквт")), s)
    return re.sub(r"[rр][tт][xх]", "rtx", s).replace("тi","ti")


def models(s):
    return {m[1]+(m[2] or "") for m in GPU.finditer(s)}


def prices(s):
    values = [int(m[1].replace(" ","")) for m in RUB.finditer(s)]
    if not values:
        m = PLAIN.search(s)
        if m and not GPU.search(m[1]):
            values = [int(m[1].replace(" ",""))]
    return values


EXTERNAL = re.compile(r"внешн\w* видеокарт|видеокарт\w* внешн|g[aа][mм]ing [bв][oо][xх]|egpu\b")


def lines(text):
    service = False
    block = []
    for raw in re.split(r"[\n;|]+", text):
        s = normalize(raw).strip()
        if not s:
            continue
        if re.search(r"обслуживани|стоимость работ|термоинтерфейс|чистка|прайс услуг", s):
            service = True
        if service:
            continue
        # An explicit price line may follow the GPU header and memory size.
        if re.search(r"[_]{4,}|^[-—]{4,}",s):
            block.clear()
        if block and re.fullmatch(r"(?:=|цена\s*[:=–-]?)\s*\d[\d ]*(?:руб\.?|р\.?|₽)?",s):
            combined = " ".join(block+[raw.strip()])
            norm = normalize(combined)
            if len(models(norm))==1 and re.search(r"\d\s*(?:gb|гб)",norm) and not re.search(
                    r"за все|сравн|достав|скидк|в месяц|продан",norm):
                raw,s = combined,norm
            block.clear()
        elif "rtx" in s and models(s) and not prices(s):
            if block and EXTERNAL.search(normalize(" ".join(block))) and "на основе" in s:
                block.append(raw.strip())
            else:
                block = [raw.strip()]
        elif block and len(block)<4 and not prices(s) and not models(s):
            block.append(raw.strip())
        else:
            block.clear()
        amounts = prices(s)
        if len(amounts) == 1 and amounts[0] > 0 and not re.search(r"скидк|доставк|в месяц|рассроч|от \d|залог|предоплат|за комплект|за все|ремонт|продано|продана", s):
            yield raw.strip(), s, amounts[0]


SYSTEM = re.compile(
    r"\b(?:сервер(?:а|ы|ов)?|моноблок|ноутбук|системный блок|рабочая станция|игровой пк|"
    r"proliant|poweredge|apollo\s*\d|thinksystem|precision\s*\d|"
    r"(?:dl|ml|r)\d{3}(?:xd|p)?|[0-9]+(?:sff|lff))\b")
BUNDLE = re.compile(r"комплект|набор|\+|(?:x99|sp3).*(?:xeon|epyc|\b26\d\d)")
CPU_CODE = re.compile(r"(?<!\d)(26\d\d[аa]?\s*[vв]\s*[34]|7(?:\d{3}|[fk]\d\d)p?)(?!\w)")
RAM_KIT = re.compile(r"(?<!\d)(\d{1,2})\s*[xх×*]\s*(\d{1,3})(?!\d)")
ACCESSORY = re.compile(r"gaming box|внешн\w+ видеокарт|\begpu\b|водоблок|система охлаждения|"
                       r"радиатор|заглушка|брелок|драйвер для|креплени|восстановление|прошивка bios")


def listing_kind(x):
    """Recognise the object sold, independently from search-keyword matches."""
    title = normalize(x["title"])
    category = x.get("category")
    if re.search(r"не запускается|не стартует|не включается|не видит память|нет изображения|сгоревш|погнуты ножки|труп\b|на запчаст|не\s*рабоч|неисправ|на ремонт",title):
        return "указана неисправность"
    if re.search(r"empty box|box only|одна коробка|просто коробка|без содержимого",title):
        return "пустая упаковка"
    if SYSTEM.search(title):
        return "готовая система или сервер"
    if category in ("board","cpu","ram","ssd") and BUNDLE.search(title) and not x["target"].startswith("ecc-kit-"):
        return "комплект вместо отдельной детали"
    if BAD.search(title) or (PART.search(SAFE_BOX.sub("",title)) and category != "bundle"):
        return "упаковка, запчасти или услуга"
    if (ACCESSORY.search(title) or EXTERNAL.search(title)) and category != "bundle":
        return "аксессуар или внешнее устройство"
    if re.search(r"только обмен|цена (?:при|с учетом) (?:обмен|трейд)|обмен без продажи",title):
        return "проверить условия обмена"
    if category == "cpu" and (len(set(CPU_CODE.findall(title))) > 1 or
                              re.search(r"на выбор|процессоры|\b[2-9]\s*[xх×*]|[2-9]\d*\s*шт",title)):
        return "несколько процессоров"
    if category == "bundle" and re.search(r"\b[2-9]\s*комплект|разн(?:ые|ых) комплект|26\*\*",title):
        return "несколько вариантов комплекта"
    if category == "ram":
        if re.search(r"lrdimm|udimm|so[- ]?dimm|non[- ]?ecc|без ecc",title):
            return "другой тип памяти"
        if len(set(re.findall(r"(?<!\d)(2133|2400|2666|2933|3200)(?!\d)",title)))>1:
            return "несколько частот памяти"
        if x["target"].startswith("ecc-kit-"):
            qty = int(x["target"].rsplit("-",1)[1])
            if not any(int(n)*int(size)==qty for n,size in RAM_KIT.findall(title)) and not re.search(r"комплект|набор",title):
                return "не подтверждён комплект памяти"
        elif RAM_KIT.search(title) or re.search(r"[2-9]\d*\s*(шт|план|модул)", title):
            return "уточнить цену за один модуль"
    return None


def ram_problem(x, text):
    if x.get("category")!="ram":
        return None
    if re.search(r"lrdimm|udimm|so[- ]?dimm|non[- ]?ecc|без ecc",text,re.I):
        return "уточнить тип памяти"
    if not re.search(r"(?<![lu])rdimm|\breg(?:istered)?\b|pc4[ -]?\d+\w*[- ]?r\b|регистров",text,re.I):
        return "нет подтверждения регистровой памяти"
    if x["target"].startswith("rdimm-"):
        speeds = set(re.findall(r"(?<!\d)(2133|2400|2666|2933|3200)(?!\d)",text))
        if len(speeds)>1:
            return "несколько частот памяти"
    return None


def board_with_cpu(x):
    if x.get("stale") or x.get("category")!="board":
        return False
    return bool(re.search(r"(?:\bс (?:двумя|2|двумя установленными) процессорами|\bс процессором|(?<!при покупке )\bс процом|\+ *(?:xeon|epyc|[еe]5)|в комплекте (?:с )?(?:процессор|xeon|epyc))",
                          normalize(x.get("description"))))


def assess(x):
    title = normalize(x["title"])
    desc = normalize(x.get("description"))
    attr = normalize(x.get("attributes"))
    target = x["target"]
    condition = ("б/у" if "состояние: б/у" in attr else
                 "новое" if "состояние: новое" in attr else "неизвестно")
    offers = []

    def result(reason):
        return dict(reason=reason, condition=condition, offers=offers)

    if x.get("category") in ("psu", "case", "cooling") or target in ("a4000", "a4500", "a5000"):
        return result("проверить модель и исполнение вручную")
    gpu = MODELS.get(target)
    sku = gpu[0] if gpu else None
    rows = list(lines(x.get("description") or ""))
    mixed = (bool(gpu and len(models(title)) > 1) or len(rows)>1 or
             bool(gpu and len({m for _,s,_ in rows for m in models(s)})>1) or
             bool(re.search(r"прайс|в ассортименте|видеокарты\b|цены в описании", title+" "+desc)))
    issue = listing_kind(x)
    if issue and issue not in ("несколько процессоров", "уточнить цену за один модуль", "несколько частот памяти",
                               "комплект вместо отдельной детали"):
        return result(issue)
    if issue and not rows:
        if issue == "уточнить цену за один модуль" and re.search(r"цена (?:указана )?за (?:одну |один |1 )?(?:планку|модуль|шт)",desc):
            issue = None
        else:
            return result(issue)
    if not desc or not x.get("detail_at"):
        return result("нужно описание")
    if x.get("stale"):
        return result("нужно обновить описание")
    if re.search(r"цена (?:указана )?(?:при|с учетом|по) (?:сдач|обмен|трейд|trade)",desc):
        return result("проверить условия обмена")
    if x.get("category")=="bundle" or target.startswith("ecc-kit-"):
        from avito_kits import whole_price
        if not whole_price(desc):
            return result("уточнить цену за комплект")
        rows = []
        mixed = False
        desc = desc.replace("цена за комплект","").replace("за все сразу","")
    if x.get("category")=="cpu":
        stated = re.search(r"модель\s*:\s*([^\n]+)",attr)
        if stated:
            def codes(value):
                return {re.sub(r"\s+","",v.replace("в","v")) for v in CPU_CODE.findall(value)}
            if codes(title) and codes(stated[1]) and codes(title).isdisjoint(codes(stated[1])):
                return result("модель в характеристиках расходится с названием")
    payment_text = "\n".join(line for line in desc.splitlines()
                             if not ("панели" in line and "бесплатн" in line and "бонус" in line))
    if RISK.search(re.sub(r"без предоплат[ыаи]?|предоплат[аы] не требу[а-я]+", "", payment_text)):
        return result("проверить условия оплаты или поставки")
    pattern = x.get("pattern")
    if target=="kc3000-2":
        pattern = r"(?=.*[kк][cс][ -]?3000)(?=.*(?:2\s*(?:тб|tb)|2048|2000))"
    for raw, s, amount in rows:
        if gpu:
            if models(s) != {sku}:
                continue
        elif not pattern or not re.search(pattern, raw, re.I):
            continue
        if x.get("category")=="cpu" and len(set(CPU_CODE.findall(s)))>1:
            continue
        if SYSTEM.search(s) or ACCESSORY.search(s) or EXTERNAL.search(s) or "на основе" in s or ram_problem(x,raw):
            continue
        if BAD.search(s) or PART.search(SAFE_BOX.sub("",s)) or re.search(r"\+|комплект|лот из|за \d+ шт",s):
            continue
        if gpu and not memory_ok(s, gpu, allow_unknown=True):
            continue
        offers.append(dict(price=amount, source="описание", evidence=raw,
                           memory_verified=not gpu or memory_ok(s,gpu)))
    if re.search(r"побрякив|гремит|не крутится|сбоит|нестабил|не запускается|не стартует|не включается|погнуты ножки", desc):
        offers.clear()
        return result("проверить техническое состояние")
    if issue and not offers:
        return result(issue)
    if mixed and BAD.search(desc) and not offers:
        return result("проверить контекст упаковки или дефекта")
    if mixed:
        return result("цены отдельных позиций" if offers else "несколько товаров без однозначной цены")
    if BAD.search(desc+" "+attr) or re.search(r"коробк\w*\s*[,.!]*\s*(?:пуст|без карт)|только упаковка",desc):
        offers.clear()
        return result("упаковка, дефект или запчасти")
    if offers:
        return result("цена из описания")
    if board_with_cpu(x):
        return result("плата с процессором в описании")
    if x.get("category")=="cpu" and re.search(r"цена за (?:оба|два|пару|2 шт)|продаю только парой",desc):
        return result("проверить цену за один процессор")
    if not gpu and not target.startswith("ecc-kit-") and target not in ("x99-kit","sp3-kit") and re.search(r"комплект|набор|\+",title):
        return result("проверить состав комплекта")
    if gpu and (models(title) != {sku} or sku not in models(desc+" "+attr)
                or not memory_ok(title+" "+desc+" "+attr,gpu)):
        return result("модель или память не подтверждена")
    if gpu and not re.search(r"видеокарт|geforce|rtx|модель:",desc+" "+attr):
        return result("тип товара не подтверждён")
    evidence = " ".join(((x.get("description") or "")+" "+(x.get("attributes") or "")).split())
    if x.get("category")=="ram" and target.startswith("rdimm-"):
        size = re.search(r"объем одного модуля, гб:\s*(\d+)",attr)
        qty = re.search(r"количество модулей в комплекте:\s*(\d+)",attr)
        if qty and int(qty[1])>1 and not re.search(r"цена (?:указана )?за 1\s*(?:шт|модуль|планку)",desc):
            return result("уточнить цену за один модуль")
        if size:
            if size[1]!=target.split("-")[1]:
                return result("не совпадает объём модуля")
            evidence += " "+size[1]+"GB"
    if x.get("category")=="board":
        evidence += " "+evidence.lower().translate(str.maketrans("асеорхуктвм","aceopxyktbm"))
    ram_text = evidence
    if x.get("category")=="ram" and target.startswith("rdimm-"):
        freq = re.search(r"тактовая частота, мгц:\s*(\d+)",attr)
        if freq and freq[1]!=target.split("-")[-1]:
            return result("не совпадает частота модуля")
        if freq and size and qty and re.search(r"цена указана за 1 модуль",desc):
            ram_text = attr+" "+" ".join(l for l in desc.splitlines()
                if "альтернатива" not in l and not re.search(r"на \d+(?:,\d+)?%",l))
    problem = ram_problem(x, x["title"]+" "+ram_text)
    if problem:
        return result(problem)
    if x.get("category")=="bundle":
        if not (re.search(r"x99|sp3|epyc",evidence,re.I) and re.search(r"xeon|epyc|26\d\d|процессор",evidence,re.I)):
            return result("проверить компоненты комплекта")
    elif not gpu and (not pattern or not re.search(pattern, evidence, re.I)):
        return result("проверить модель")
    if x.get("price"):
        offers.append(dict(price=x["price"], source="карточка", evidence=x["title"], memory_verified=True))
    return result("соответствует по тексту" if offers else "нет цены")


def memory_ok(s, gpu, allow_unknown=False):
    sizes = {int(n) for n in re.findall(r"(?<!\d)([468]|1[026]|24)\s*(?:gb|гб|g\b)",s)}
    return sizes == {gpu[1]} or (not sizes and allow_unknown)

XEON = re.compile(r"\b[eе]5[- ]?26\d\d\s*[vв][34]\b")


def conditional_positions(x):
    """Require a stated price basis, and keep special terms outside medians."""
    if x.get("category")=="board":
        board = re.search(r"\b(?:s8030|h12ssl[- ]?i|x99[- ]?f8)\b", normalize(x["title"]))
        if not board:
            return []
        offers = []
        for raw in x["description"].splitlines():
            s = normalize(raw)
            special = re.search(r"при покупке с проц(?:ом|ессором) цена (?:материнки|платы) (?:будет )?(\d{4,6})\b",s)
            variant = re.search(r"версия [cс] 10гбит.*цена (\d{4,6})\b.*резерв",s)
            match = special or variant
            if match:
                offers.append(dict(model=board[0].upper()+(" 10GbE" if variant else ""),price=int(match[1]),
                    evidence=raw,id=x["id"],url=x["url"],observed=x["detail_at"],review=True,
                    terms="в резерве" if variant else "цена платы при покупке с CPU"))
        return offers
    if x.get("category")!="cpu":
        return []
    out = []
    previous = ""
    for raw in (v.strip() for v in x["description"].splitlines() if v.strip()):
        s = normalize(raw)
        names = []
        if re.search(r"[mм]одели\s*:",normalize(previous)) and re.fullmatch(
                r"[^\w]*цена\s*:\s*[\d ]+\s*(?:₽|руб\.?)\s+за процессор[.!]*",s):
            names = XEON.findall(normalize(previous))
            amount = prices(s)
            basis = "за один на выбор"
            evidence = previous+" / "+raw
        elif re.fullmatch(r"[^\w]*цена за самовывоз [сc] наличной оплатой\s+[\d ]{4,7}[! .₽]*",s):
            names = XEON.findall(normalize(x["title"]))
            amount = [int(re.sub(r"\D","",s))]
            basis = "самовывоз за наличные"
            evidence = raw
        else:
            previous = raw
            continue
        if len(amount)==1 and amount[0]>0:
            for name in dict.fromkeys(names):
                model = re.sub(r"[eе]5[- ]?(\d+)\s*[vв]",r"E5-\1 v",name)
                out.append(dict(model=model,price=amount[0],evidence=evidence,id=x["id"],url=x["url"],
                                observed=x["detail_at"],review=True,terms=basis))
        previous = raw
    return out


def catalogue(x):
    """Additional model/price pairs from a price list, including non-target GPUs."""
    if listing_kind(x) in ("указана неисправность","пустая упаковка","упаковка, запчасти или услуга","готовая система или сервер"):
        return []
    if not x.get("description") or x.get("stale"):
        return []
    result = conditional_positions(x)
    rows = list(lines(x["description"]))
    if len(rows) < 2 and len(models(normalize(x["title"]))) < 2:
        return result
    for raw, s, amount in rows:
        if BAD.search(s) or PART.search(SAFE_BOX.sub("",s)) or RISK.search(s) or SYSTEM.search(s) or (ACCESSORY.search(s) and not EXTERNAL.search(s)) or "+" in s:
            continue
        names = models(s)
        if len(names)==1 and ("rtx" in s or ("rtx" in normalize(x["title"]) and re.search(r"\d{1,2}\s*(?:gb|гб)",s))) and "rx " not in s:
            model = ("eGPU " if EXTERNAL.search(s) else "")+"RTX "+next(iter(names)).upper()
            size = re.search(r"(?<!\d)(\d{1,2})\s*(?:gb|гб)",s)
            if size:
                model += " "+size[1]+"GB"
        else:
            parts = re.findall(r"\be5[- ]?26\d\d\s*[vв][34]\b|\bepyc\s*7\w{3}p?\b|\b(?:h12ssl[- ]?i|krpa[- ]?u16|romed8[- ]?2t|m393[a-z0-9-]+|mta[a-z0-9-]+)\b",s)
            if len(parts)!=1:
                continue
            model = parts[0].upper()
        result.append(dict(model=model,price=amount,evidence=raw,id=x["id"],url=x["url"],
                           observed=x["detail_at"],review=bool(RISK.search(normalize(x["description"])))))
    return result
