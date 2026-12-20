"""A second pass over returned searches. Kits use the lot price only."""
import json
import re
from datetime import datetime
from html import escape
from urllib.parse import parse_qsl, urlsplit

from avito_quality import board_with_cpu, normalize, SYSTEM, BAD, RISK, RUB

BOARD = re.compile(r"(?i)(?:[xх]99(?:[ -]?(?:f8d?|bd4|[a-z]\d[fmd]?|d8|mr9d|qd4|[a-z]+\d+))?|"
                   r"h1[12](?:ssl|d)[a-z0-9-]*|romed8[- ]?2t|mz32[- ]?ar[01]|s8030\w*|krpa[- ]?u16|"
                   r"sp3|wrx80|c621a?|zx[- ]?(?:du)?99\w+|2011[- /]3|x10(?:dal|drd|drl|srl)\w*|z10pa-d8)")
CHIP = re.compile(r"(?i)(?<!\d)(?:26\d\d[aа]?\s*-?\s*[vв]\s*[34]\b|epyc\s*7(?:\d{3}|[fkd]\d\d)p?\b|i7[- ]?\d{4}[kx])")
KIT = re.compile(r"комплект|набор|связка|мать\s*\+|материнская плата.+процессор")
RAM = re.compile(r"(?<!\d)(?:8|16|24|32|48|64|96|128|192|256|384|512)\s*(?:gb|гб|гбайт|g)\b",re.I)
RAM_KIT = re.compile(r"(?<!\d)([2-9]|1[0-6])\s*(?:[xх×*]|(?:план\w*|шт\.?|штук\w*|модул\w*)?\s*по\s+)(8|16|32|64|128)(?!\d)")
CPU = re.compile(r"xeon|epyc|[еe]5[- ]?26|\bпроц(?:ессор)?\b|i7-")
COUNT = re.compile(r"\b(?:две|четыре|восемь)\s+планк|\b(?:[2-9]|[1-9]\d)\s*(?:шт|штук|процессор|модул|планк)|\b[2-9]\s*[хx×*]\s*(?:26\d\d|[eе]5|epyc)")
VARIANT = re.compile(r"26\*|0[-–]\d+\s*(?:gb|гб)|на выбор|вариант|можно без|разные|комплекты\b|\b[2-9]\s+комплект")
MEMORY = re.compile(r"ecc|rdimm|reg\b|pc4-|серверн|m393")
SIGNAL = re.compile(r"не запускается|не стартует|не включается|на запчасти|сломана|пустая коробка|"
                    r"условно[- ]рабоч|не грузить|не реагирует на кнопку|не работаю[тщ]|"
                    r"работоспособность (?:под вопрос|неизвестна|не провер)|не знаю.{0,15}работает ли|"
                    r"не (?:видит|определя[ею]т|проходит пост)|без гарантии работоспособности")


def parts(title):
    s = normalize(title)
    if re.search(r"[xх]79|сис\.блок",s) or SYSTEM.search(s) or SIGNAL.search(s) or BAD.search(s.replace("можно без видеокарты","")):
        return None
    board = BOARD.search(s)
    chips = list(dict.fromkeys(CHIP.findall(s)))
    cpu = CPU.search(s)
    ram = RAM.findall(s)
    count = RAM_KIT.search(s)
    explicit = KIT.search(s)
    component = bool(board or re.search(r"материнская плата|мат\.?плата|мать\b|\bплата\b",s))
    has_cpu = bool(cpu or (chips and board))
    paired = re.search(r"\b(?:с|и)\s+(?:проц|(?:intel |amd )?(?:xeon|zeon|epyc|[еe]5))",s)
    if re.search(r"\b(?:совместим\w*|под|для)\s+(?:проц|(?:intel |amd )?(?:xeon|epyc|[еe]5))",s) and not explicit and "+" not in s:
        return None
    if component and (explicit or ("+" in s and (has_cpu or ram)) or (has_cpu and ram)
                      or paired or (board and chips and re.search(r"\bплата\b",s))
                      or (board and chips and re.search(r"huananzhi|machinist|supermicro",s))):
        if re.search(r"epyc|sp3|h12|h11|s8030|romed|krpa|mz32",s):
            family = "SP3 / EPYC"
        elif re.search(r"[xх]99|zx[- ]?(?:du)?99|2011[- /]3|26\d\d\s*v[34]",s):
            family = "X99 / LGA2011-3"
        elif re.search(r"zx[- ]?du99|wrx80|c621|xeon|ddr4|процессор, память|мать\+проц",s):
            family = "Плата и компоненты"
        else:
            return None
    elif (MEMORY.search(s) or re.search(r"\b(?:ddr[45]|память|озу|ram)\b",s)) and (count or COUNT.search(s) or explicit) and (ram or count) and "ddr3" not in s and not (cpu or chips):
        family = "Набор памяти"
    elif cpu and chips and COUNT.search(s):
        family = "Лот процессоров"
    elif explicit and (cpu or chips) and (ram or "ddr4" in s):
        family = "Процессор и память"
    else:
        return None
    return dict(family=family,board=board[0] if board else None,
                cpu=", ".join(chips) if chips else None,
                memory=count[0] if count else ", ".join(ram) or None,
                cooler="кулер" in s,variable=bool(VARIANT.search(s)))


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS kits(
        run INTEGER,id TEXT,at TEXT,data TEXT,PRIMARY KEY(run,id))""")


def ingest(db,run,card,price_matches):
    ensure(db)
    cfg = json.loads(db.execute("SELECT config FROM plans WHERE run=?", (run,)).fetchone()[0])
    import avito_hourly as a
    found = {}
    for page in db.execute("SELECT * FROM pages WHERE run=? ORDER BY at", (run,)):
        if set(json.loads(page["missing"])) - {"s","q","pmin","pmax","d","f","cd","localPriority"}:
            continue
        group = json.loads(page["config"])
        bounds = dict(parse_qsl(urlsplit(a.search(cfg,group,page["page"])).query))
        for raw in json.loads(page["rows_json"]):
            if cfg.get("stream"):
                from avito_flow import accepts
                if not accepts(raw,page["page"]<0,set(json.loads(page["missing"]))):
                    continue
            hints = parts(raw.get("title") or "")
            if not hints:
                continue
            try:
                item = card(raw,dict(group, title_pattern=None, exclude=[]),cfg)
            except ValueError:
                continue
            if not item or not price_matches(item["price"],bounds):
                continue
            lid = item["id"]
            previous = found.get(lid,{})
            sources = previous.get("sources",[])
            if page["target"] not in sources:
                sources.append(page["target"])
            found[lid] = dict(item,**hints,sources=sources,at=page["at"],target="kit",category="bundle",
                              conflict=bool(previous and (previous.get("conflict") or previous["price"]!=item["price"]
                                                          or previous["title"]!=item["title"])))
    if cfg.get("stream"):
        for record in db.execute("SELECT i.data,d.at FROM inspections i JOIN details d USING(run,id) WHERE i.run=?",(run,)):
            item = json.loads(record[0])
            hints = parts(item["title"])
            if hints and item.get("price"):
                old = found.get(item["id"],{})
                found[item["id"]] = dict(item,**hints,sources=old.get("sources",item["aliases"]),
                    at=record[1],target="kit",category="bundle",conflict=bool(old and
                        (old.get("conflict") or old["price"]!=item["price"] or old["title"]!=item["title"])))
    for x in a.snapshot(db,run):
        if x["id"] in found or x["stale"] or not x.get("price") or x["price"]>150000:
            continue
        modules = re.search(r"количество модулей в комплекте:\s*(\d+)",normalize(x.get("attributes")))
        if board_with_cpu(x):
            hints = parts(x["title"]+" + процессор "+x["description"][:160])
        elif modules and int(modules[1])>1 and x.get("category")=="ram":
            hints = parts(x["title"]+" "+modules[1]+" шт")
        else:
            continue
        if hints:
            item = {k:x.get(k) for k in ("title","url","price","id","author","rating","reviews","at","delivery")}
            found[x["id"]] = dict(item,**hints,sources=[x["target"]],target="kit",category="bundle",conflict=False)
    if cfg.get("stream"):
        from avito_stream import delivery_ids
        shipped=delivery_ids(db,run)
        for item in found.values():
            item["stream"]=True
            if item.get("delivery") is None and item["id"] in shipped:
                item.update(delivery=True,delivery_source="d=1")
    with db:
        if db.execute("SELECT 1 FROM pages WHERE run=?", (run,)).fetchone():
            db.execute("DELETE FROM kits WHERE run=?", (run,))
        db.executemany("INSERT OR REPLACE INTO kits VALUES(?,?,?,?)",
                       ((run,k,v["at"],json.dumps(v,ensure_ascii=False)) for k,v in found.items()))
    return found


def same_card(item, detail):
    """A newer detail with a different title or price cannot price an earlier lot."""
    title = detail.get("currentTitle")
    if title and " ".join(normalize(title).split()) != " ".join(normalize(item["title"]).split()):
        return False
    for key in ("currentPrice", "price"):
        value = detail.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, str):
            price = re.fullmatch(r"(\d{1,3}(?: \d{3})+|\d+)\s*(?:₽|руб\.?|р\.?)?", normalize(value).strip())
            if not price:
                return False
            value = int(price[1].replace(" ", ""))
        if type(value) is not int or value != item["price"]:
            return False
    return True


def whole_price(desc, price=None):
    text = " ".join(normalize(desc).split())
    text = re.sub(r"\b(?:отдельно|поштучно|по отдельности) не прода(?:ю|ется|ются|м)\b", "", text)
    if re.search(r"\bза (?:1(?:\b|шт)|одн\w*|шт|модул|планк|процессор|плату|штуку)|поштучно|на выбор|цена от\b|"
                 r"без памяти|отдельно|разные цены|по отдельности|за единицу|можно без|за каждый|"
                 r"не за (?:весь |все )?(?:комплект|набор|лот|все\b)|за [2-9]\d* (?:шт|план|модул)|"
                 r"\bне (?:прода\w*|только|комплектом|набором)|\bбез (?:платы|процессора|кулера|озу)",text):
        return False
    amounts = {int(m[1].replace(" ","")) for m in RUB.finditer(text)}
    if len(amounts)>1 or (amounts and price is not None and price not in amounts):
        return False
    return bool(re.search(r"\bза (?:весь |все )?(?:комплект|набор|лот|все|обе|оба|пару)\b|"
                          r"\bтолько (?:комплектом|вместе|набором|лотом)\b|"
                          r"\b(?:продаю|продам|продается|продаются) (?:все )?(?:комплектом|набором|одним лотом)\b", text))


def snapshot(db,run):
    from avito_observation_quality import unreliable
    for row in db.execute("""SELECT k.data,d.at,d.data,
                (SELECT p.data FROM kits p WHERE p.id=k.id AND p.run=d.run)
        FROM kits k LEFT JOIN details d ON d.id=k.id AND d.run=(
            SELECT max(run) FROM details WHERE run<=k.run AND id=k.id)
        WHERE k.run=? ORDER BY json_extract(k.data,'$.family'),json_extract(k.data,'$.price')""",(run,)):
        x = json.loads(row[0])
        detail = json.loads(row[2] or "{}")
        prior = json.loads(row[3] or "{}")
        desc = normalize(detail.get("description"))
        whole = False
        from avito_stream import screen
        if row[1] and row[1]>=x["at"]:
            x.update({k:detail[k] for k in ("rating","reviews","delivery") if detail.get(k) is not None})
        issue = screen(x)
        if issue and x.get("stream"):
            reason = issue
        elif SIGNAL.search(desc) or unreliable(x["title"]+"\n"+desc):
            reason = "проверить состояние или подлинность"
        elif x["conflict"] or x["variable"] or not same_card(x, detail):
            reason = "варианты или разные цены"
        elif not desc or prior.get("price")!=x["price"] or prior.get("title")!=x["title"] or (
                datetime.fromisoformat(x["at"])-datetime.fromisoformat(row[1])).total_seconds()>86400:
            reason = "нужно описание"
        elif BAD.search(desc) or SIGNAL.search(desc) or RISK.search(desc.replace("цена за комплект","").replace("за все сразу","")):
            reason = "проверить состояние и условия"
        elif whole_price(desc, x["price"]):
            reason = "есть указание цены за комплект"
            whole = True
        else:
            reason = "уточнить, за что цена"
        if (desc and not x["cpu"] and prior.get("price")==x["price"] and prior.get("title")==x["title"]
                and same_card(x,detail) and row[1] and abs(
                    (datetime.fromisoformat(x["at"])-datetime.fromisoformat(row[1])).total_seconds()) <= 86400):
            cpu_codes = set(CHIP.findall(desc))
            if len(cpu_codes)==1 and re.search(r"xeon|хеоn|epyc|процессор|стоят",desc):
                x["cpu"] = cpu_codes.pop()+" (в описании)"
        yield dict(x,detail=detail,detail_at=row[1],whole=whole,reason=reason)


def render(kits):
    def e(v):
        return escape(str(v if v is not None else "—"))
    out = [f"""<h2 id="kits">Комплекты и лоты · {len(kits)} уникальных ID</h2>
      <p>Состав из заголовков всех поисков. Цена на обложке может относиться к одной детали.
      В цену отдельных компонентов сумма не переносится. Наличие и совместимость требуют проверки.</p>
      <section><table><tr><th>Семейство<th>Карточка и состав<th>На обложке, ₽<th>Основание<th>Найдено через"""]
    for x in kits:
        from avito_hourly import canonical
        canonical(x["url"])
        out.append(f"""<tr><td>{e(x["family"])}<td><a href="{e(x['url'])}" rel="noreferrer">{e(x['title'])}</a>
            <br><small>Платформа {e(x['board'])} · CPU {e(x['cpu'])} · ОЗУ {e(x['memory'])}
            {' · кулер' if x['cooler'] else ''}</small>
            <details><summary>Автор и описание</summary>{e(x.get('author'))} · отзывов {e(x.get('reviews'))} · {e(x.get('review_grade'))} · {e(x.get('city'))}
            <pre>{e(x['detail'].get('attributes'))}

{e(x['detail'].get('description'))}</pre></details>
            <td>{e(x["price"])}<td>{e(x["reason"])}<td>{e(', '.join(x['sources']))}""")
    return "".join(out)+"</table></section>"

def save(db, run, write):
    import avito_hourly as a
    ingest(db,run,a.card,a.price_matches)
    kits = list(snapshot(db,run))
    write("kits.json",a.dump(dict(run=run,kits=kits)))
    write("kits.html", """<!doctype html><html lang=ru><meta charset=utf-8>
    <meta name=viewport content="width=device-width,initial-scale=1">
    <title>Комплекты · Авито</title><style>
    body{font:16px/1.5 system-ui;margin:4%;color:#163249;background:#f0f5f5}
    section{overflow:auto}table{border-collapse:collapse;background:white;width:100%}
    th,td{padding:12px;text-align:left;vertical-align:top;border-bottom:1px solid #ddd}
    a{color:#006769}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:45vw}
    summary{cursor:pointer}small{color:#526575}</style>
    <a href="index.html">Сводка</a> · <a href="coverage.html">Все запросы</a>
    """+f" · Цикл № {run}"+render(kits)+"</html>")
    return len(kits)
