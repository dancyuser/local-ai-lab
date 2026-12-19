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
FAULT=re.compile(r"сломана?\b|сломанн\w*|с дефектом|перестал[аио]? работать|не выдает картинку|сгорел[аи]? (?:чип|контроллер)|отказ кулера|не работа(?:ет|ют)\b|неисправ(?:ен|на|ны)\b|не запускается|не включается|нет изображения|нерабоч\w*|не рабоч\w*")
MULTI=re.compile(r"процессоры\b|материнские платы|на выбор|ассортимент|прайс|разные модели|комплектующие для")
AUX=re.compile(r"^(?:задние планки|оригинальный блок питания|держатель|планка для материнской|рельсы hpe|арктик|arctic cooling|сжо\b|thermalright|корпус\b|задняя планка|рамка крепления|райзер|модуль (?:шифрования|tpm)|блок питания|карта расширения|водяное охлаждение)|\btpm\s*2[.,]0\b")
EXTRA=re.compile(r"продам комплект\b|состав лота|продаю комплектом|одним лотом|весь лот|две планки|две плашки|связка\b|за обе|набор из|лот \d+|вместе с процессором")
PRICE=re.compile(r"(?:цена\s*[:=-]?\s*|[-=–—]\s*|\(\s*)(\d[\d ]{2,6})\s*(?:руб|[рp₽]|\)|$)",re.M)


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
    mentions={k:count(lead,p) for k,p in PARTS.items() if re.search(p,lead)}
    if len(attr["sets"])==1 and "ram" in mentions:
        mentions["ram"]=attr["sets"][0]["modules"]
    bad=FAULT.search(condition)
    risk="parts" if "parts" in flags or re.search("под донор",lead) else (
        "broken" if bad or "broken" in flags else "unchecked" if ot.UNKNOWN.search(condition) or re.search(r"условно рабоч|работоспособность.{0,30}не ?знаю|без проверки|не (?:полностью |вполне )?(?:исправ|в рабочем состоянии|все работает)",condition) else
        "working" if re.search(r"полностью исправ|в рабочем состоянии|все работает|полностью рабоч",lead) else "unknown")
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
             re.search(r"корпус.{0,28}с бп|с (?:двумя |2 )?процессор|процессор с материн|материнка.{0,12}\+ i[3579]|в комплекте с процессорами|платформа intel xeon|[xх]99.{0,25}\+ 26\d\dv|плата.{0,20}\+\s*(?:cpu|xeon|озу)|[xх]99.{0,24}(?:[еe]5[- ]?\d{4}|\d{4}v[34])",t)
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
    elif kit:
        form="bundle"
    elif AUX.search(t) or category=="accessory":
        form="accessory"
    elif MULTI.search(t) or re.search(r"запчасти|на выбор|несколько|разборк|наборы|только обмен",t):
        form="unclear"
    elif (category in ("cpu","gpu","ssd","board","ram") or PLATFORM.search(t)
          or re.search(r"\b(?:radeon|z690|ddr-4|arc a7|kc3000|pc[34]l?-|supermicro|zx 99|[еe]5[- ]?\d{4}|rx\s*\d{4}|hm[aт]\w{5}|mta\w{5}|[2-9]\d{3}\s*v[34])",t)) and re.search(r"\d{2}",t):
        form="product"
    else:
        form="unclear"
    return dict(composition=form,condition=risk,wear=attr["condition"] if attr["condition"] in ("новое","б/у") else None,
                mentions=mentions,models=attr["models"],memory_sets=attr["sets"],quantity=attr["quantity"],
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
