"""Independent composition, condition and price evidence. No network or DB writes."""
import re
from functools import lru_cache

import avito_offer_types as ot
from avito_preliminary import attributes, suggest, PLATFORM

PARTS = {
    "board": r"материн\w* плат|материнк|мат\.?\s*плат|мать\b|[xх]99|матплата",
    "cpu": r"процессор|проц\b|cpu\b|[xх][eе][oо]n|[еe]5[- ]?\d{4}|epyc|ryzen|i[3579]-\d",
    "ram": r"оператив\w* памят|озу\b|планк\w* памят|модул\w* памят|плашк|ram\b|ddr[345]\b|rdimm",
    "gpu": r"видеокарт|rtx\s*\d|gtx\s*\d|geforce|radeon",
    "ssd": r"ssd\b|твердотельн",
    "cooler": r"кулер|сжо\b|охлаждени[ея]",
    "case": r"корпус\b",
    "psu": r"блок\w* питания|бп\b",
}
NUM=r"(?:\d{1,2}|дв[ае]|двумя|двух|три|четыре|четырьмя|четырех|восемь)"
WORDS=dict(два=2,две=2,двумя=2,двух=2,три=3,четыре=4,четырьмя=4,четырех=4,восемь=8)
FAULT=re.compile(r"сломана?\b|сломанн\w*|с дефектом|имеются дефекты|под запчасти|перестал[аио]? работать|не выдает картинку|сгорел[аи]? (?:чип|контроллер)|отказ кулера|не работа(?:ет|ют)\b|неисправ(?:ен|на|ны)\b|не запускается|плата не запустилась\b|не завел(?:ась|ся|ись)|не включается|нет изображения|картинки нет(?:у)?\b|изображение не выводится|погнуты \d+ ножки|нерабоч\w*|не рабоч\w*")
MULTI=re.compile(r"процессоры\b|материнские платы|на выбор|ассортимент|прайс|разные модели|комплектующие для")
AUX=re.compile(r"^(?:задние планки|оригинальный блок питания|держатель|планка для материнской|рельсы hpe|арктик|arctic cooling|сжо\b|thermalright|корпус\b|задняя планка|рамка крепления|райзер|модуль (?:шифрования|tpm)|блок питания|карта расширения|водяное охлаждение)|\btpm\s*2[.,]0\b")
EXTRA=re.compile(r"в комплекте с процессор|продам комплект\b|состав лота|продаю комплектом|одним лотом|весь лот|две планки|две плашки|связка\b|за обе|набор из|лот \d+|вместе с процессором")
PRICE=re.compile(r"(?:цена\s*[:=-]?\s*|[-=–—]\s*|\(\s*)(\d[\d ]{2,6})\s*(?:руб|[рp₽]|\)|$)",re.M)


# Positive descriptions of appearance alone are not proof of operation.
POSITIVE_DESCRIPTION = re.compile(
    r"\b(?:в (?:хорошем|отличном|идеальном) состоянии|в идеале|"
    r"состояние (?:карты )?[:—-]? *(?:отличное|идеальное|близко к новому|как у новой)|отличного состояния)\b")
OPERATION = re.compile(
    r"\b(?:полностью исправ(?:ен|на|ны|но|ная|ный|ное|ные)|в (?:рабочем|исправном) состоянии|все работает|"
    r"полностью рабоч\w*|работа(?:ет|ют) (?:на отлично|исправно|без (?:проблем|нареканий)|стабильно)|"
    r"исправно работа(?:ет|ют)|проверен[аоы]?[, ]+работа(?:ет|ют)|"
    r"работа(?:ет|ют) отлично без сбоев|все тесты уверенно проходит|"
    r"работоспособность проверена тестами|"
    r"проблем и нареканий нет|технически исправ(?:ен|на|ны|но)|"
    r"(?:видео)?карта (?:исправна|рабочая)|рабочая на 100%)\b")
DOUBT = re.compile(
    r"\b(?:условно рабоч|полу ?рабоч|работоспособность.{0,30}не ?знаю|без проверки|"
    r"не (?:полностью |вполне )?(?:исправ|в (?:исправном|рабочем) состоянии|все работает)|"
    r"не проверял|не проверен|неизвестно.{0,24}работа|состояние неизвестно|"
    r"проверить нет возможности|работа(?:ет|ют) (?:только|через раз|с перебоями)|"
    r"есть нюанс|есть ньюанс|есть скол|иногда вылетает|иногда зависает|"
    r"не всегда (?:запускается|работает)|с артефактами|нет изо\b|не дает картинку|появляются артефакты|"
    r"не дает изображени|работает нестабильно|нестабильно работает|под вос{1,2}тановление|на вос{1,2}тановление|"
    r"не видится в биосе|не проходит тест|тесты не проходит|ошибки в тестах|тесты с ошибками|"
    r"результат отрицательный|до поломки|после этого не запуска|коротнуло)")
DELIVERY_REFUSED = re.compile(
    r"(?:\bтолько самовывоз|(?:^|[.!?\n])\s*самовывоз\s*[.!]?\s*$|(?:^|(?<=[.!?,\n]))\s*без (?:авито[ -]?)?доставки\s*(?:[.!?,\n]|$)|доставки нет\b|доставки в другие регионы нет\b|"
    r"доставк\w*[^.!?\n]{0,50}\bне (?:отправ|пользуюсь|занимаюсь|работаю|могу отправ)|"
    r"не (?:отправлю|отправляю|высылаю)(?:\s+(?:авито[ -]?)?доставк\w*)?\b|"
    r"доставк\w*[^.!?\n]{0,50}отправить не могу)")
LIMITED = re.compile(
    r"(?:почтой россии|сд[эе]к(?:ом)?|5[pр][oо][sс][tт]|яндексом|"
    r"без (?:предварительного )?согласования|новым и плохим аккаунтам)[, ]+(?:я )?не отправ(?:лю|ляю)\b|"
    r"доставкой по городу не занимаюсь|доставк\w*.{0,20}по (?:согласованию|договоренности)")
STOCK = re.compile(r"\bв наличии\s+([2-9]|\d{2})\s+(?:одинаковых|шт\b|шту[кч]|процессор)")
# Functionality, packaging, a brand attribute and authenticity are different
# claims. A positive claim about one must not settle uncertainty about another.
AUTHENTICITY = re.compile(
    r"\b(?:(?:подлинност[ьи]|оригинальност[ьи])(?: товара| изделия| устройства)?\s+"
    r"(?:не (?:гарантир|ручаюсь|подтвержд|провер|доказан|установлен)|под вопросом|сомнитель)|"
    r"не (?:могу |буду )?(?:гарантир\w*|подтверд\w*|ручаюсь|знаю|уверен\w*)"
    r"[^.!?\n]{0,35}\b(?:подлинн\w+|оригинал\w*)\b|"
    r"сомневаюсь в (?:его |ее )?(?:подлинности|оригинальности)|"
    r"гарантии (?:подлинности|оригинальности) нет|"
    r"не ?оригинал\b|(?:оригинал|подлинник)\s*(?:или|/)\s*(?:копия|реплика|подделка)|"
    r"(?:возможно|вероятно|может быть|похоже на)[,\s]+(?:копи[яю]|реплик[ау]|подделк[ау]))")
# Avoid assigning a fan's or a previous device's condition to the item.
OTHER_SUBJECT = re.compile(
    r"\b(?:вентилятор\w*|кулер\w*|подсветк\w*|порт\w*|разъем\w*|старая карта|до поломки|раньше|ранее)"
    r"[^.!?\n]{0,32}$")


def operating_claim(text):
    for claim in OPERATION.finditer(text):
        before=text[max(0,claim.start()-60):claim.start()]
        if OTHER_SUBJECT.search(before) or re.search(r"\b(?:не|если|пока|был[аои]?)\s+$",before):
            continue
        if re.match(r"\s*(?:\?|был[аои]?\b|только\b|кроме\b|за исключением)",text[claim.end():]):
            continue
        return claim[0]


def count(text,pat):
    m=re.search(r"\b("+NUM+r")\s*(?:[xх*×]\s*)?(?:"+pat+r")",text)
    if m:
        return WORDS.get(m[1]) or int(m[1])


@lru_cache(maxsize=4096)
def inspect_offer(title,body):
    t=ot.normalize(title).strip()
    condition=t+"\n"+ot.normalize(body)
    text=condition[:len(t)+5001]
    lead=text[:650]
    denial=r"\bне (?:сломана?|неисправ(?:ен|на|ны)|нерабоч\w*|с дефектом)\b"
    condition=re.sub(denial,"",condition)
    flags,prices=ot.cues(re.sub(denial,"",title,flags=re.I),re.sub(denial,"",body,flags=re.I))
    attr=attributes(title,body)
    count_text=re.sub(r"\b[vв][eе]ntus\s+[23][xх]\b","ventus",lead)
    if (re.search(r"\bsupermicro\s+x10",t) and "материнская плата" in t
            and not re.search(r"в комплекте|с памятью|с озу|планк|модулями",lead)):
        # In a board specification, 8xDDR4 denotes slots, not eight memory modules.
        count_text=re.sub(r"\b\d{1,2}[xх]ddr4(?=\s*[,/])","ddr4",count_text)
    mentions={k:count(count_text,p) for k,p in PARTS.items() if re.search(p,lead)}
    if len(attr["sets"])==1 and "ram" in mentions:
        mentions["ram"]=attr["sets"][0]["modules"]
    bad=FAULT.search(condition)
    # A single Latin character can be stuck to the first word after copy/paste.
    evidence=operating_claim(re.sub(r"(?m)^[a-z](?=полностью )","",condition))
    risk="parts" if "parts" in flags or re.search("под донор",lead) else (
        "broken" if bad or "broken" in flags else "unchecked" if ot.UNKNOWN.search(condition) or DOUBT.search(condition) else
        "working" if evidence else "unknown")
    doubtful=bool(AUTHENTICITY.search(condition.translate(str.maketrans("aceopxykbtmh","асеорхуквтмн"))))
    if doubtful and risk in ("working","unknown"):
        risk="unchecked"
    # Do not let a generic working claim override a disclosed intermittent issue.
    if risk in ("working","unknown") and re.search(
            r"полу[ -]?рабоч\w+|выкидыва\w* (?:разные )?фокусы|дребезжит (?:один из )?(?:вентилятор|кулер)|"
            r"(?:стабильно |работает )только при (?:минус |[-−])\s*\d+\s*мгц",
            condition.translate(str.maketrans("aceopx","асеорх"))):
        risk="unchecked"
    claim="positive_description" if risk=="unknown" and POSITIVE_DESCRIPTION.search(condition) else None
    pkg="box" in flags
    rows=set()
    for line in text.splitlines()[1:]:
        if ot.EXCLUDE_PRICE.search(line) or re.search("гаранти|месяц|настройк|рассроч|безнал|наличн|заказ|б/н",line):
            continue
        if (m:=PRICE.search(line)) and 0<int(m[1].replace(" ",""))<=150000:
            rows.add(line.strip())
    multi="multi" in flags or (len(rows)>=2 and bool(MULTI.search(lead)))
    unit=attr["price_basis"]
    kit=bool("bundle" in flags or EXTRA.search(lead) or unit=="за комплект" or
             re.search(r"корпус.{0,28}с бп|с (?:двумя |2 )?процессор|процессор с материн|материнка.{0,12}\+ i[3579]|в комплекте с процессор|платформа intel xeon|[xх]99.{0,25}\+ 26\d\dv|плата.{0,20}\+\s*(?:cpu|xeon|озу)|[xх]99.{0,24}(?:[еe]5[- ]?\d{4}|\d{4}v[34])",t)
             or ("board" in mentions and "cpu" in mentions and
                 re.search(r"(?:плат\w*|[xх]99).{0,50}(?:[+,]\s*(?:проц|xeon)|с двумя процессор)",lead)))
    category=suggest(title)
    if pkg:
        form="box"
    elif "service" in flags or "wanted" in flags:
        form=flags[0]
    elif multi:
        form="multi"
    elif "system" in flags or re.search(r"^(?:ретро |игровой )?ноутбук\b|^нетбук|^ретро пк|^imac\b|^dell r\d{3}",t):
        form="system"
    elif kit or category=="bundle":
        form="bundle"
    elif category in ("psu","cooling","case") and not MULTI.search(t):
        form="product"
    elif AUX.search(t) or category=="accessory":
        form="accessory"
    elif MULTI.search(t) or re.search(r"запчасти|на выбор|несколько|разборк|наборы|только обмен",t):
        form="unclear"
    elif (category in ("cpu","gpu","ssd","board","ram") or PLATFORM.search(t)
          or re.search(r"\b(?:radeon|z690|ddr-4|arc a7|kc3000|pc[34]l?-|supermicro|zx 99|[еe]5[- ]?\d{4}|rx\s*\d{4}|hm[aт]\w{5}|mta\w{5}|[2-9]\d{3}\s*v[34])",t)) and re.search(r"\d{2}",t):
        form="product"
    else:
        form="unclear"
    stock=STOCK.search(condition)
    if not stock and not unit and re.search(r"в наличии несколько\b",condition):
        unit="уточнить количество и цену"
    restrictions=list(LIMITED.finditer(condition))
    delivery_text=condition.translate(str.maketrans("aceopx","асеорх"))
    # A seller may contradict a pickup-only headline with a conditional delivery offer.
    conditional=r"\bтолько самовывоз(?:ом)?[, ]+доставкой отправлю\b"
    restrictions=restrictions or LIMITED.search(delivery_text) or re.search(conditional,delivery_text)
    delivery=LIMITED.sub(" ",re.sub(conditional," ",delivery_text))
    return dict(composition=form,condition=risk,authenticity_risk=doubtful,
                wear=attr["condition"] if attr["condition"] in ("новое","б/у") else None,
                condition_evidence=evidence if risk=="working" else None,condition_claim=claim,
                delivery_refused=bool(DELIVERY_REFUSED.search(delivery)),delivery_restricted=bool(restrictions),
                mentions=mentions,models=attr["models"],memory_sets=attr["sets"],quantity=int(stock[1]) if stock else attr["quantity"],
                defect=condition[max(0,bad.start()-18):bad.end()+45] if bad else None,
                price_basis="по позициям" if multi and not pkg else unit,
                prices=prices if form=="multi" else [],contains_bundle=kit and not pkg)


def label(info):
    if info["composition"] in ("box","service","wanted"):
        return info["composition"]
    if info["condition"] in ("broken","parts"):
        return info["condition"]
    if info["condition"]=="unchecked":
        return "unclear"
    return info["composition"]
