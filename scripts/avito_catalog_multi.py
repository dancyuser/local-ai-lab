"""Review-only line prices. No cover price, automatic promotion or lot division."""
import re

from avito_offer_types import BUY, SERVICE, EXCLUDE_PRICE, IDENTITY, FAULT, PARTS
from avito_quality import normalize, RUB, PLAIN


SKIP = re.compile(
    r"сравн|дешевле|дороже|аналог|экономи|ранее|покупал|обошл|в магазин|на рынке|"
    r"доплат|стоимость сборки|за все|вместе за|итого|за оба|общая цена|продан|в резерве|нет в наличии|"
    r"при покупке|обмен|залог|в подарок|куплю|выкуп|меняю|докуп|на авито|пересыл|"
    r"примерно|обычно|рассроч|стои[лт]|было|цена от|состояние на фото|расходы|по запросу")
ONLY_LOT = re.compile(
    r"только (?:вместе|комплектом|одним лотом|целиком)|не (?:разбиваю|дербаню)|"
    r"(?:по отдельности|отдельно|по частям) не (?:прода|отда)|единым лотом|одним лотом")
SEPARATE = re.compile(r"по отдельности|можно отдельно|по частям|по позициям|цены отдельно")
BUNDLE = re.compile(r"\b(?:комплект|набор|связка)\b|\s*\+\s*(?:[а-яa-z]|\d+\s*(?:гб|gb))")
UNIT = re.compile(r"\b(?:за (?:одну?|1|шт|планк|модул)|поштучно)|/\s*шт")
AMBIGUOUS = re.compile(r"(?<![\w-])\d[\d ]{2,6}\s*(?:[/–—-]|или)\s*\d{3,}")
# PC4-2133P and LA-7092P are identifiers, even when OCR uses Cyrillic р.
CODE = re.compile(r"[\w]-\d{3,6}[pр]\b")
BULLET = re.compile(r"^[\s•✅👉❗️\-]*(?:\d{1,2}[.)]\s*)?")
CONTACT = re.compile(r"https?://|www\.|@|\d{9,}")


def _position(line):
    if (not line or len(line)>190 or EXCLUDE_PRICE.search(line) or SKIP.search(line)
            or FAULT.search(line) or PARTS.search(line) or CONTACT.search(line) or AMBIGUOUS.search(line) or line.startswith(("+","➕"))):
        return
    text=CODE.sub(lambda m:m[0][:-1]+"pcode",line)
    text=re.sub(r"(?<=\d)p(?=[\s.,/]|$)","р",text)
    prices=list(RUB.finditer(text))
    if not prices:
        plain=PLAIN.search(text)
        if not plain or (plain[0].startswith("-") and plain.start() and text[plain.start()-1].isalnum()):
            return
        prices=[plain]
    if len(prices)!=1:
        return
    m=prices[0]
    # Reject part suffixes followed by a Cyrillic Р or Latin P in another SKU.
    if (m[1].startswith("0") or re.search(r"\w-$",text[:m.start(1)])
            or (m.end()<len(text) and text[m.end()].isalnum())):
        return
    price=int(m[1].replace(" ",""))
    if not 0<price<=150000 or (m.start() and text[m.start()-1].isalnum() and m[0][0].isdigit()):
        return
    name=BULLET.sub("",text[:m.start()]).strip(" :=-—–(").replace("pcode","p")
    if (not IDENTITY.search(name) or re.search(r"(?:\bот|\+|/)$",name)
            or re.search(r"\b(?:или|вместо)\b",name) or not re.search(r"\d",name)):
        return
    basis="комплект" if BUNDLE.search(name) else "за штуку" if UNIT.search(text) else "уточнить"
    return dict(name=name,price=price,basis=basis)


def classify(row,body,attributes):
    """Return line evidence for distinct items, or None for indivisible offers."""
    title=normalize(row.get("title"))
    if (row.get("pending") or not body or FAULT.search(title) or PARTS.search(title) or BUY.search(title) or SERVICE.search(title)
            or (row.get("offer_type") or {}).get("kind") in {"wanted","service","box"}):
        return
    text=normalize(body)
    if ONLY_LOT.search(text):
        return
    kit=(row.get("kit_hint") or row.get("category")=="bundle" or BUNDLE.search(title)
         or (row.get("offer_facts") or {}).get("contains_bundle"))
    separate=SEPARATE.search(text)
    if kit and not separate:
        return
    items={}
    conflicts=set()
    for line in re.split(r"[\n;|]+",text):
        item=_position(line.strip())
        if not item:
            continue
        key=" ".join(item["name"].split())
        if key in items and items[key]["price"]!=item["price"]:
            conflicts.add(key)
        items[key]=item
    lines=[v for k,v in items.items() if k not in conflicts]
    if len(lines)<2:
        return
    warnings=["Проверьте наличие, состав и цену каждой позиции. Цена объявления не переносится на список."]
    if (row.get("offer_type") or {}).get("kind") in {"parts","broken"}:
        warnings.append("Объявление содержит признаки неисправности. Сверьте состояние каждой позиции.")
    if conflicts:
        warnings.append("Исключены позиции с противоречивыми ценами.")
    if any(v["basis"]=="уточнить" for v in lines):
        warnings.append("Не везде указано, за сколько единиц назначена цена.")
    return dict(reason="В описании указаны отдельные цены разных позиций",items=lines,
                caveats=warnings,review_only=True)
