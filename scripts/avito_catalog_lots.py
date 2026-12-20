"""Conservative recognition of mixed component kits and explicit memory lots."""
import re

from avito_quality import normalize
from avito_offer_types import ACCESSORY, BOX, BUY, SERVICE, SYSTEM

BOARD = re.compile(r"\b(?:[xх]99|материн\w* плат|(?:asus|strix) maximus\b|материнк|мат\.? ?плат|плат[ауы]\b|мать\b|h1[12]ssl|romed8|krpa)")
CPU = re.compile(r"\b(?:проц(?:ессор\w*)?\b|cpu\b|xeon|epyc|[eе]5[- ]?\d{4}|26\d\d\s*[vв][34]|i[357][- ]?\d{4})")
MEM = re.compile(r"\b(?:озу|памят|оператив|ram\b|rdimm|ddr[345]\s+\d+\s*(?:гб|gb)|\d+\s*(?:гб|gb)\s*ddr)")
COOL = re.compile(r"\b(?:кулл?ер|башня\b)")
KIT = re.compile(r"\b(?:комплект|набор|связка|комбо|лот)\b(?! (?:поставки|кабелей|коробка|документов|креплений|для доставки))")
JOIN = re.compile(r"\+\s*(?:мат|плат|мать|проц|[еe]5|xeon|epyc|i[357]|[xх]99|ddr|озу|памят|кул|[1-9]\d*\s*(?:gb|гб|[vв][34]))|\b(?:с|и|плюс) (?:установленным |двумя |2 )?(?:процессор|память|материн|xeon|озу|кулером)")
OPTION = re.compile(r"доплат|при желании|дополнительно|могу (?:отдать|добавить|предложить)|опционально|на выбор|отдельно можно|отдельно могу|отдельно прода")
SKU = re.compile(r"\b(\d{1,2})\s*[хx×*]\s*(4|8|16|32|64|128)\s*(?:гб|gb)\b")
UNIT = re.compile(r"\bза (?:1 |одну |один )?(?:шт|модул|планк|плашк|единиц|процессор)|\bпоштучно")
WHOLE = re.compile(r"\bза (?:весь |все )?(?:комплект|набор|лот|пару|все|об[ае]\b)|цена (?:только )?комплекта")
COUNT = re.compile(r"\b(\d{1,2}|две|два|четыре|восемь)\s*(?:модул|планк|плашк|шт\b|процессор)")
WORDS = {"две":2,"два":2,"четыре":4,"восемь":8}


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
    detail_kit = KIT.search(detail) or JOIN.search(detail)
    parts = []
    for pat,name in ((BOARD,"Плата"),(CPU,"Процессор"),(MEM,"Память"),(COOL,"Кулер")):
        if pat.search(head) or (detail_kit or KIT.search(head)) and pat.search(detail):
            parts.append(name)
    if ("Память" not in parts and "Плата" in parts and
            re.search(r"\b\d+\s*(?:gb|гб)\b",head) and not re.search("rtx|gtx|видеокарт",head)):
        parts.append("Память")
    if re.search(r"без (?:оперативной )?(?:памяти|озу)",main) and "Память" in parts:
        parts.remove("Память")
    mixed = len(parts)>=2 and (KIT.search(main) or JOIN.search(main))
    memory = bool(re.search(r"памят|озу|рам\b|ddr[345]|rdimm|ecc",head))
    pairs = {(int(n),int(v)) for n,v in SKU.findall(main) if int(n)>=2}
    pairs.update((int(n),int(v)) for v,n in re.findall(
        r"\b(4|8|16|32|64|128)\s*(?:gb|гб)\s*[хx×*]\s*([2-9]|1[0-6])\b",head))
    unit, whole = bool(UNIT.search(text+"\n"+title)), bool(WHOLE.search(text+"\n"+title))
    warnings = []
    qty = None
    # RAM sellers commonly mention compatible boards and processors.
    memory_only = memory and not (BOARD.search(head) and (JOIN.search(head) or KIT.search(head))) and not re.search(r"материн|плат[аыу]\b|xeon|epyc|\bпроцессор|[еe]5[- ]?\d{4}|26\d\d[vв][34]",head)
    if mixed and not memory_only:
        reason = "Комплект компонентов"
    elif memory_only or (CPU.search(head) and not BOARD.search(head)):
        counts = {int(v) if v.isdigit() else WORDS[v] for v in COUNT.findall(main)}
        counts.update(n for n,v in pairs)
        if memory_only and isinstance(attributes,str):
            count = re.search(r"количество модулей в комплекте:\s*(\d+)", normalize(attributes))
            if count:
                counts.add(int(count[1]))
        if not counts or max(counts)<2 or not (KIT.search(main) or whole or (pairs and not unit)):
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
    if OPTION.search(text) or intent.get("options") or facts.get("price_basis")=="по позициям":
        warnings.append("Есть варианты состава или доплата")
    if any(values and values != [amount] for values in (intent.get("prices"),facts.get("prices"),row.get("price_hints"))):
        warnings.append("Уточнить привязку цены")
    basis = "lot" if whole and not unit else "unit" if unit and not whole else "unknown"
    quoted=set()
    for m in re.finditer(r"\bцена за (?:весь )?комплект\s*[:=–—-]?\s*([1-9]\d{0,2} \d{3}|[1-9]\d{2,5})\s*(?:руб|р\b|₽)",text):
        quoted.add(int(m[1].replace(" ","")))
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
    return dict(reason=reason,components=parts,quantity=qty,price=amount,price_basis=basis,quoted_totals=sorted(quoted),
                lot_price=amount if whole and not warnings else None,warnings=warnings,review_only=True)
