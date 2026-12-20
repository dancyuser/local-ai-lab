"""Local offer-intent hints. No network access or automatic rejection."""
from collections import Counter
from functools import lru_cache
import json
import math
import re

from avito_quality import normalize, RUB, PLAIN

NAMES = dict(product="Отдельный товар", box="Коробка или упаковка", broken="Неисправный товар",
             parts="На запчасти", bundle="Комплект", multi="Несколько товаров с ценами",
             system="Готовый компьютер или сервер", accessory="Аксессуар",
             service="Ремонт как услуга", wanted="Покупка", unclear="Требует проверки")

BOX = re.compile(r"^(?:(?:продаю|прода[юм]тся|продам|продается)\s+)?(?:(?:только|пустая|пустую|оригинальная|оригинальную|одна|просто)\s+)*(?:коробк[аиу]|упаковк[ауи]|empty box|box only)\b")
FAULT = re.compile(r"не\s*рабоч|полурабоч|неисправ|не запускается|не стартует|не включается|не реагирует на кнопку|нет изображения|изображения нет|не видит видеокарт|под восстановление|(?:под|на|в) ремонт\b|работает не\s*стабильно|нестабильно работает|проблемная видеокарта|не работает\b|выдает (?:ошибк|артефакты)")
PARTS = re.compile(r"на запчаст|на детали|на разбор|в разбор(?:е|ку)|\bразбор (?:на )?запчаст|\bдонор(?:ом|а|ство)?\b")
UNKNOWN = re.compile(r"работоспособност[ьи].{0,16}(?:не провер|проверить нечем|неизвестн|под вопросом)|после ремонта не провер|не проверялась|проверить не на чем|не знаю.{0,8}работает|только обмен\b|обмен без продажи")
BUY = re.compile(r"^(?:срочно\s+)?(?:куплю|купим|ищу для покупки|скупаю|скупаем|приобрету|выкуплю|требуется купить|скупка(?!\s*\+))\b")
SERVICE = re.compile(r"^(?:услуги? (?:по )?ремонт|ремонтирую|ремонтируем|ремонт (?:и |компьютер|материнск|ноутбук|видеокарт|плат|пк\b|сервер)|выполняю ремонт|занимаюсь ремонтом)")
SYSTEM = re.compile(r"^(?:игровой |офисный |мощный |новый )?(?:(?:hp|hpe|dell) (?:dl\d|poweredge|proliant)|пк\b|системный блок|компьютер\b|сервер\b|ноутбук\b|рабочая станция\b|моноблок\b)")
ACCESSORY = re.compile(r"^(?:новый |оригинальный |комплект |набор )?(?:кулер|радиатор|охлаждени[ея]|водоблок|вентилятор|кабель|переходник|заглушк|крепление|система охлаждения|термопроклад|кожух|бэкплейт|адаптер|зарядное устройство|блок питания для ноутбука)")
KIT = re.compile(r"\b(?:комплект|связка|набор|комбо)\b(?! (?:поставки|полный|документов|кабелей|винтов|коробка))|(?:материнск\w* плат\w*|матплата|х99|x99).{0,42}(?:\+|(?:с|и|плюс) процессор)|\b[2-9]\s*[хx×*]\s*(?:8|16|32|64)\s*(?:gb|гб)")
PRODUCT = re.compile(r"видеокарт|процессор|материнск|оперативн|ddr[345]|rtx|gtx|xeon|epyc|geforce|ssd|ryzen|память|rdimm")
EXCLUDE_PRICE = re.compile(r"доставк|диагностик|обслуживан|замена|термопаст|стоимость работ|скидк|ремонт|аренда|продано|продана|доплата за|оптом|предоплат|подарок за|тестирован|самовывоз")
IDENTITY = re.compile(r"[a-zа-я]\S*\d|(?:rtx|gtx|rx|xeon|epyc)\s+\d|\d\s*(?:гб|gb|tb|тб|ddr)|\b(?:процессор|материнская|кулер|видеокарта|память|кабель|блок питания)\b")

# These disclosures are sometimes in the final paragraph, after the specifications.
MISSING = re.compile(
    r"\b(?:без|нет|отсутству(?:ет|ют)|лишена?)\s+(?:самого\s+)?(?:графическ\w+ |видео[ -]?)?"
    r"(?:чип[аов]*|процессора gpu|кристалла|gpu|гпу|гп|видеопамяти)\b(?![ -]?(?:сет|биос|драйвер))|"
    r"\b(?:видео[ -]?)?(?:чип|gpu|гпу|гп|кристалл|видеопамять)\s+"
    r"(?:(?:был[аи]?|уже)\s+)?(?:снят[аы]?|срезан[аы]?|выпаян[аы]?|отпаян[аы]?|отсутствует|нет)\b|"
    r"\b(?:выпаял[аи]?|снял[аи]?|демонтировал[аи]?)\s+(?:графический |видео[ -]?)?(?:чип|gpu|гпу|гп|кристалл)\b")
DISCLOSED = re.compile(
    r"\b(?:перестал[аио]? (?:работать|запускаться|включаться)|не (?:выводит|выдает|дает) "
    r"(?:картинку|изо(?:бражени[ея])?)|(?:нет|без) изо\b|картинки нет|сломана?\b|сломанн\w*|"
    r"с дефектом|(?:появляются|выдает|есть) артефакты|с артефактами|сгорел[аи]? (?:чип|контроллер)|"
    r"не (?:определяется|видится) в биосе|не проходит тест|не работают\b)")
UNCERTAIN = re.compile(
    r"\b(?:условно рабоч|не полностью исправ|не провер(?:ял|ен)|работает через раз|"
    r"работает все[, ]+кроме|все работает[, ]+кроме|требуется диагностика|"
    r"состояние неизвестно|проверить нет возможности|цена (?:условная|для привлечения|указана за одну из)|"
    r"цен[ау] (?:уточняйте|уточнять|в описании|в личных сообщениях))")
EXPLICIT_KIT = re.compile(
    r"\b(?:прода[юм] (?:новый |готовый )?комплект\b(?! (?:поставки|документов|кабелей|винтов))|"
    r"(?:две|четыре|восемь) (?:плашк|планк|модул)|комплект [хx]99\b|"
    r"в комплекте (?:отдам|идет|прилагается) (?:процессор|память|озу)|сборка на (?:intel )?xeon\b|"
    r"(?:материнск\w+ плат\w*|матплата|[xх]99)\s*\+\s*(?:процессор|xeon|cpu))")


def condition_text(text):
    # Exclude common negations. Keep disclosures in other clauses of that line.
    text=re.sub(r"(?:^|(?<=[,.!?\n]))[^,.!?\n]*(?:не интересуют|не принимаю|не покупаю|старый нерабочий хлам)[^,.!?\n]*","",text)
    text=re.sub(r"(?:в случае|при обнаружении|при выявлении) неисправност\w*","",text)
    text=re.sub(r"если (?:отдаете|сдаете|привозите) (?:свою )?неисправную","",text)
    return re.sub(r"без неисправност\w*|нет неисправност\w*|неисправностей нет|"
                  r"\bне (?:сломана?|неисправ(?:ен|на|ны)|нерабоч\w*|с дефектом)\b|"
                  r"\bне (?:на запчасти|донор|для разбора)\b","",text)


def price_options(text):
    """Multiple amounts on one line remain alternatives, never exact prices."""
    choices=[]
    for line in normalize(text).splitlines():
        if len(line)>170 or EXCLUDE_PRICE.search(line):
            continue
        line=re.sub(r"(?<=\d)p(?=[\s.,/]|$)","р",line)
        if not re.search(r"(?:/|\bили\b)",line):
            continue
        amounts=[int(m[1].replace(" ","")) for m in RUB.finditer(line)]
        if len(amounts)>1 and IDENTITY.search(line):
            choices.append(dict(line=line.strip(),amounts=amounts))
    return choices


def price_rows(text):
    """Only separate labelled lines; do not attach a cover price to a model."""
    seen=set()
    out=[]
    previous=""
    for raw in re.split(r"[\n;|]+",normalize(text)):
        line=raw.strip()
        context=previous
        previous=line
        if re.match(r"^[💰 ]*цена\s*:",line) and IDENTITY.search(context) and not RUB.search(context):
            # This may be a configuration total, not the price of the add-on.
            if re.search(r"комплект|конфигураци",context) and not EXCLUDE_PRICE.search(context):
                line=context+" "+line
        line=line.strip()
        if not line or len(line)>170 or EXCLUDE_PRICE.search(line):
            continue
        line=re.sub(r"(?<=\d)p(?=[\s.,/]|$)","р",line)
        matches=list(RUB.finditer(line))
        if not matches and (m:=PLAIN.search(line)):
            matches=[m]
        if len(matches)!=1:
            continue
        m=matches[0]
        if m.start() and (line[m.start()-1].isalnum() or (m.start()>1 and line[m.start()-1] in ".," and line[m.start()-2].isdigit())):
            continue
        name=re.sub(r"^\s*(?:\d{1,2}[.)]\s*)?","",line[:m.start()]).strip(" -=:•–—❗️👉")
        value=int(m[1].replace(" ",""))
        if (not IDENTITY.search(name) or re.search(r"\bот$",name)
                or not 0<value<=150000 or name in seen):
            continue
        seen.add(name)
        out.append((name,value))
    return out


def features(title,description):
    title=normalize(title).strip()
    body=normalize(description).strip()
    return " ".join((title+" "+title+" "+body[:500]).split())


def cues(title,description):
    t=normalize(title).strip(" .!⚡️🔥✅")
    d=normalize(description).strip(" .!⚡️🔥✅")
    lead=d[:420]
    rows=price_rows(description)
    flags=[]
    text=t+"\n"+d
    if (BOX.search(t) or (BOX.search(lead) and re.search(r"коробк\w* (от|из[- ]под|для)|без видеокарты|пустая",lead))
            or re.search(r"(?<!не )\bтолько (?:оригинальная |пустая )*(?:коробка|коробку|упаковка)|пустая коробка без|box only|"
                         r"прода(?:ю|м|ется) (?:пустую |пустая )?(?:коробку|упаковку|коробка|упаковка) (?:для|от|из-под)\b",text)):
        flags.append("box")
    condition=condition_text(text)
    if (PARTS.search(condition) or re.search(r"под донор\w*|под разборку",condition)
            or MISSING.search(condition)):
        flags.append("parts")
    if SERVICE.search(t) or SERVICE.search(lead):
        flags.append("service")
    if BUY.search(t) or (BUY.search(lead) and not re.search(r"прода(?:м|ю|ется|жа)|обмен|трейд",lead)):
        flags.append("wanted")
    if FAULT.search(condition) or DISCLOSED.search(condition):
        # A repairable device may be offered for salvage as an alternative.
        # Keep both flags. An explicitly missing chip still means parts.
        if (flags==["parts"] and not MISSING.search(condition)
                and re.search(r"(?:ремонт|восстановление)\s*(?:/|или)\s*(?:на )?(?:донор|запчаст)",condition)):
            flags.insert(0,"broken")
        else:
            flags.append("broken")
    if (len(rows)>=2 or price_options(d) or len(re.findall(r"цена\s*\d{3,6}\s+если",d))>=2
            or len(re.findall(r"\b\d+\s*фото\s*[=-]\s*\d{3,6}\b",d))>=2):
        if len(rows)>=2 and flags and flags[0]=="broken" and not FAULT.search(t):
            # A defect of one priced row is not evidence about the entire list.
            # Preserve "broken" so the lot still requires a condition review.
            flags.insert(0,"multi")
        else:
            flags.append("multi")
    if UNKNOWN.search(text) or UNCERTAIN.search(condition):
        flags.append("unclear")
    from avito_preliminary import suggest
    standalone = suggest(title) in ("psu","cooling","case")
    if ACCESSORY.search(t) and not standalone:
        flags.append("accessory")
    if SYSTEM.search(t) and not re.search(r"пк комплект|комплект для",t):
        flags.append("system")
    if (EXPLICIT_KIT.search(t) or EXPLICIT_KIT.search(lead)
            or re.search(r"корпус.{0,48}\bс (?:бп|блоком питания)\b|\bddr\s*[345]\b.{0,30}\b[248]\s*[xх×]\s*[48]\b",t)
            or (re.search(r"\b[xх]99\b|материнская плата",t)
                and re.search(r"(?m)^процессор (?:intel )?xeon [eе]5[- ]\d{4}\b",lead))
            or re.search(r"\+\s*(?:корпус|кулер|озу|проц|xeon|ryzen|r[3579]\s*\d{4}|i[3579]-\d{4})",t)
            or KIT.search(t) or re.search(r"(?:х99|x99).{0,20}(?:dual|дуал) xeon",t) or re.search(r"^(?:продам |продаю |новый )?(?:комплект|связка|набор)\b(?! (?:полный|поставки|коробка))|состав комплекта|готовый комплект|готовую сборку|плата в комплекте с процессором|за весь комплект",lead)):
        flags.append("bundle")
    if not flags and (standalone or PRODUCT.search(t) or re.match(r"модуль памяти|мат\.\s*плата",t)) and re.search(
            r"продам (?:видеокарту|процессор|материнскую плату)|полностью (?:рабоч|исправ)|в отличном состоянии|без дефектов|рабочая плата|серверный модуль|полностью проверен",lead):
        flags.append("product")
    return flags,rows


def weak_label(title,description):
    evidence,_=cues(title,description)
    if evidence:
        return evidence[0]
    if PRODUCT.search(normalize(title)) and description:
        return "product"


@lru_cache(maxsize=2)
def _read_model(path,stamp):
    return json.loads(path.read_text(encoding="utf8"))


def load_model(path):
    try:
        return _read_model(path,path.stat().st_mtime_ns)
    except (OSError,ValueError):
        return None


def predict(model,text):
    # Same char_wb analyzer as the trainer, without importing sklearn in Chrome's host.
    counts=Counter()
    vocab=model["vocabulary"]
    for word in text.split():
        w=" "+word+" "
        for size in (3,4):
            for i in range(max(1,len(w)-size+1)):
                idx=vocab.get(w[i:i+size])
                if idx is not None:
                    counts[idx]+=1
            if len(w)<=size:
                break
    weights={i:n*model["idf"][i] for i,n in counts.items()}
    norm=math.sqrt(sum(x*x for x in weights.values())) or 1
    scores=[b+sum(row[i]*v for i,v in weights.items())/norm
            for b,row in zip(model["bias"],model["weights"])]
    top=max(range(len(scores)),key=scores.__getitem__)
    return model["classes"][top],round(1/sum(math.exp(v-scores[top]) for v in scores),4)


def classify(title,description="",model=None):
    evidence,rows=cues(title,description)
    prediction,score=predict(model,features(title,description)) if model else (None,None)
    if evidence:
        kind,method=evidence[0],"rule"
    elif prediction in ("product","bundle","accessory","system") and score>=0.65:
        kind,method=prediction,"model"
    elif not model and PRODUCT.search(normalize(title)):
        kind,method="product","rule"
    else:
        kind,method="unclear","review"
    return dict(kind=kind,method=method,flags=evidence,model=prediction,score=score,
                prices=rows if kind=="multi" else [],
                options=price_options(description) if kind=="multi" else [])


@lru_cache(maxsize=8192)
def _cached(path,stamp,title,body):
    return classify(title,body,_read_model(path,stamp))


def hints(path):
    """Bind one model revision per report, avoiding retraining or loading sklearn."""
    model=load_model(path)
    if not model:
        return None
    stamp=path.stat().st_mtime_ns
    # Long descriptions must still be checked through the final sentence.
    def hint(title, body):
        if len(body)>8000 or len(title)>300:
            return classify(title,body,model)
        return _cached(path,stamp,title,body)
    return hint
