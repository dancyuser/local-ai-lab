"""Conservative evidence checks shared by market bands and current baskets."""
import re
from avito_quality import normalize

INVALID = re.compile(
    r"\b(?:р[еи]плик[аиу]|подделк[аи]|копи[яи]|не ?оригинал|без (?:gpu|гпу|чипа|видеочипа)|"
    r"отсутствует (?:gpu|гпу|чип|видеочип)|(?:gpu|гпу|чип) (?:снят|отсутствует)|"
    r"нет изо(?:бражения)?|не запускается|глючн\w*|на запчасти|заглушк\w*|накладк\w*|"
    r"пока еще не на руках|состояние неизвестно|неисправн(?:ая|ый|ое|ые)|неисправен|"
    r"не включается|не работает|не ?рабоч\w*|донор|только коробка|без гарантии работоспособности)\b")
MIXED = str.maketrans("aceopxykbtmh","асеорхуквтмн")


def unreliable(text):
    from avito_facets import AUTHENTICITY
    s = normalize(text)
    folded = s.translate(MIXED)
    return bool(INVALID.search(s) or INVALID.search(folded) or AUTHENTICITY.search(folded))


def rubles(value):
    price = re.fullmatch(r"(\d[\d\s]*)(?:[.,]00)?\s*(?:₽|руб\.?)?", str(value or "").strip())
    return int("".join(price[1].split())) if price else None


def conflict(list_price, card_price, title, body):
    if card_price and list_price and rubles(card_price) != list_price:
        return "price"
    if unreliable(title + "\n" + (body or "")):
        return "risk"
    return None
