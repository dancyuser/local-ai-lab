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


def lines(text):
    service = False
    for raw in re.split(r"[\n;|]+", text):
        s = normalize(raw).strip()
        if not s:
            continue
        if re.search(r"обслуживани|стоимость работ|термоинтерфейс|чистка|прайс услуг", s):
            service = True
        if service:
            continue
        amounts = prices(s)
        if len(amounts) == 1 and amounts[0] > 0 and not re.search(r"скидк|доставк|в месяц|рассроч|от \d|залог|предоплат|за комплект|за все|ремонт|продано|продана", s):
            yield raw.strip(), s, amounts[0]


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

    gpu = MODELS.get(target)
    sku = gpu[0] if gpu else None
    rows = list(lines(x.get("description") or ""))
    mixed = (len(models(title)) > 1 or len(rows)>1 or
             len({m for _,s,_ in rows for m in models(s)})>1 or
             bool(re.search(r"прайс|в ассортименте|видеокарты\b|цены в описании", title+" "+desc)))
    if BAD.search(title) or PART.search(SAFE_BOX.sub("",title)):
        return result("упаковка, запчасти или услуга")
    if not desc or not x.get("detail_at"):
        return result("нужно описание")
    if x.get("stale"):
        return result("нужно обновить описание")
    if RISK.search(desc):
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
        if BAD.search(s) or PART.search(SAFE_BOX.sub("",s)) or re.search(r"\+|комплект|лот из|за \d+ шт",s):
            continue
        if gpu and not memory_ok(s, gpu, allow_unknown=True):
            continue
        offers.append(dict(price=amount, source="описание", evidence=raw,
                           memory_verified=not gpu or memory_ok(s,gpu)))
    if re.search(r"побрякив|гремит|не крутится|сбоит|нестабил", desc):
        offers.clear()
        return result("проверить техническое состояние")
    if mixed and BAD.search(desc) and not offers:
        return result("проверить контекст упаковки или дефекта")
    if mixed:
        return result("цены отдельных позиций" if offers else "несколько товаров без однозначной цены")
    if BAD.search(desc+" "+attr) or re.search(r"коробк\w*\s*[,.!]*\s*(?:пуст|без карт)|только упаковка",desc):
        offers.clear()
        return result("упаковка, дефект или запчасти")
    if offers:
        return result("цена из описания")
    if not gpu and target not in ("x99-kit","sp3-kit") and re.search(r"комплект|набор|\+",title):
        return result("проверить состав комплекта")
    if gpu and (models(title) != {sku} or sku not in models(desc+" "+attr)
                or not memory_ok(title+" "+desc+" "+attr,gpu)):
        return result("модель или память не подтверждена")
    if gpu and not re.search(r"видеокарт|geforce|rtx|модель:",desc+" "+attr):
        return result("тип товара не подтверждён")
    if not gpu and (not pattern or not re.search(pattern, (x.get("description") or "")+" "+(x.get("attributes") or ""), re.I)):
        return result("проверить модель")
    if x.get("price"):
        offers.append(dict(price=x["price"], source="карточка", evidence=x["title"], memory_verified=True))
    return result("соответствует по тексту" if offers else "нет цены")


def memory_ok(s, gpu, allow_unknown=False):
    sizes = {int(n) for n in re.findall(r"(?<!\d)([468]|1[026]|24)\s*(?:gb|гб|g\b)",s)}
    return sizes == {gpu[1]} or (not sizes and allow_unknown)

def catalogue(x):
    """Additional model/price pairs from a price list, including non-target GPUs."""
    if not x.get("description") or x.get("stale"):
        return []
    rows = list(lines(x["description"]))
    if len(rows) < 2 and len(models(normalize(x["title"]))) < 2:
        return []
    result = []
    for raw, s, amount in rows:
        if BAD.search(s) or PART.search(SAFE_BOX.sub("",s)) or RISK.search(s) or "+" in s:
            continue
        names = models(s)
        if len(names)==1 and ("rtx" in s or re.search(r"\d{1,2}\s*(?:gb|гб)",s)) and "rx " not in s:
            model = "RTX "+next(iter(names)).upper()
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
