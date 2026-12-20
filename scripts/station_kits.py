"""Read-only, exploratory kit valuation. All prices in RUB."""
import json
import re
from collections import Counter, defaultdict
from statistics import median


def evaluate(price, included, wanted, ranges):
    """Quantities by SKU. Unknown unit upper bounds remain open."""
    if type(price) is not int or price <= 0:
        raise ValueError("positive lot price required")
    for qty in [*included.values(), *wanted.values()]:
        if type(qty) is not int or qty <= 0:
            raise ValueError("invalid quantity")
    for lo, hi in ranges.values():
        if not 0 <= lo <= hi:
            raise ValueError("invalid range")

    def subtotal(items):
        low = sum(ranges.get(k, (0, None))[0]*n for k, n in items.items())
        high = sum(ranges[k][1]*n for k, n in items.items()) if items.keys() <= ranges.keys() else None
        return [low, high]

    have, need = Counter(included), Counter(wanted)
    useful = subtotal(have & need)
    missing = subtotal(need - have)
    total = subtotal(have)
    lo, hi = useful
    residual = {}
    unknown = sorted(have.keys() - ranges.keys())
    if len(unknown) == 1:
        k = unknown[0]
        a, b = subtotal({s:n for s,n in included.items() if s != k})
        residual[k] = [(price-b)/have[k], (price-a)/have[k]]
    return dict(lot_rub=price, components=total, standalone=subtotal(need),
                missing=missing, surplus=subtotal(have-need),
                lot_plus_missing=[price+x if x is not None else None for x in missing],
                savings=[lo-price, hi-price if hi is not None else None],
                discount_pct=[round(100*(1-price/x), 2) if x else None for x in useful],
                unknown=unknown, inferred_unit_residual=residual,
                conclusion="cheaper" if lo>price else "no_saving" if hi is not None and hi<=price else "uncertain")



# Market profiles used only for exploratory price intervals. A board family or
# CPU socket never identifies a model. Memory profiles are comparable by class,
# not guaranteed replacements for a particular DIMM.
CPU_RE = re.compile(r"(?<!\d)(26\d\d[aа]?)\s*-?\s*[vв]\s*([34])\b")
EPYC_RE = re.compile(r"\bepyc\s*[- ]?(7(?:\d{3}|[fkd]\d\d)p?)\b")
BOARD_RE = re.compile(
    r"\b(?:huananzhi\s+[xх]99[- ]?(?:f8d?|qd4|bd4)(?:[ -](?:plus|gaming))?"
    r"|(?:supermicro\s+)?h1[12](?:ssl-[ict]|dsi)"
    r"|(?:gigabyte\s+)?mz32[- ]?ar[01]|(?:asrock(?: rack)?\s+)?romed8[- ]?2t"
    r"|(?:tyan\s+)?s8030[a-z0-9]*|(?:asus\s+)?(?:z10pa[- ]?d8|krpa[- ]?u16))\b")
DIMM_RE = re.compile(r"\b(?:m393[a-z0-9]{7,12}-[a-z0-9]{3,8}|ct(?:8|16|32|64)g4r[a-z0-9]{5,12})\b")
DEFECT = re.compile(r"не тестировал|не проверял|не проверен|неисправ|под восстановление|погнут|не видит|"
                    r"битый|битая|битые|не работает|ошибк[аи]|без чипа|куплю|выкуп|реплика|муляж|"
                    r"нерабоч|под ремонт|сломал|сломан|на ремонт|с дефект|брак|сгоре")
SALES = re.compile(r"\b(?:в наличии|осталось)\s+\d+|за пару|за все|за оба|по отдельности|только вместе|"
                   r"цена (?:договорная|от )|обмен|можно с|в подарок|комплектом|на выбор|(?:2|два) процессора")
DUAL = re.compile(r"\b(?:[2-9]|два|двумя|пара)\s*(?:[хx*×]\s*)?(?:проц|шт|xeon|epyc|[eе]5|26\d\d)|"
                  r"\b[хx*×]\s*2\b|двухпроцессор|dual\b")
PAIR = re.compile(r"\b(?:2|два|двумя)\s*(?:[хx*×]\s*)?(?:проц|(?:amd |intel )?(?:xeon|epyc)|[eе]5|26\d\d)")
SPEED = re.compile(r"(?<!\d)(2133|2400|2666|2933|3200)(?!\d)")


def cpu_keys(text):
    return {"E5-"+m[1].replace("а","a")+"v"+m[2] for m in CPU_RE.finditer(text)} | {
        "EPYC-"+m[1].upper() for m in EPYC_RE.finditer(text)}


def board_keys(text):
    return {"board:"+re.sub(r"[- ]", "", m[0].replace("х","x")).upper()
            for m in BOARD_RE.finditer(text)}


def ram_key(title, text, gib):
    dimms = set(DIMM_RE.findall(title))
    if len(dimms)==1:
        return "part:"+next(iter(dimms)).upper()
    speeds = set(SPEED.findall(text))
    if (not dimms and len(speeds)==1 and gib in (8,16,32,64,128)
            and re.search(r"\bddr\s*4\b|\bpc4[- ]", text)
            and re.search(r"\brdimm\b|\breg(?:istered)?\b|регистров",text)
            and not re.search(r"lrdimm|udimm|so[- ]?dimm|non[- ]?ecc|без ecc|ddr\s*[35]",text)):
        return f"class:DDR4-RDIMM-{gib}GiB-{next(iter(speeds))}"


def module_pack(title, detail):
    """Only use an explicit module count × size. Never infer 4×16 from 64."""
    import avito_kits as kits
    attributes = kits.normalize(detail.get("attributes"))
    counts = {int(x) for x in re.findall(r"количество модулей в комплекте:\s*(\d+)",attributes)}
    packs = {(int(n),int(gib)) for n,gib in kits.RAM_KIT.findall(title)}
    if len(packs)==1:
        qty, size = next(iter(packs))
        amounts = {int(re.match(r"\d+",m)[0]) for m in kits.RAM.findall(title)}
        if amounts <= {qty*size,size} and (not counts or counts=={qty}):
            return qty, size
    return None, None


def standalone(item, detail):
    """Return just a comparable part key or None, never names, URLs or descriptions."""
    import avito_kits as kits
    from avito_observation_quality import unreliable
    from urllib.parse import urlsplit
    price = item.get("price")
    rating = detail.get("rating")
    if rating is None:
        rating = item.get("rating")
    city = item.get("city") or urlsplit(item.get("url") or "").path.strip("/").split("/")[0]
    delivery = detail.get("delivery")
    if delivery is None:
        delivery = item.get("delivery")
    if (type(price) is not int or not 0<price<=150000 or type(rating) not in (float,int)
        or not 4.7<=rating<=5 or (city!="sankt-peterburg" and delivery is not True)
        or item.get("mixed") or item.get("seller_issue") or not kits.same_card(item,detail)):
        return None
    title = kits.normalize(item.get("title"))
    desc = kits.normalize(detail.get("description"))
    attr = kits.normalize(detail.get("attributes"))
    text = title+" "+desc
    if (not title or not desc.strip() or "+" in title or kits.SYSTEM.search(title) or kits.parts(title)
        or unreliable(text)
        or any(rx.search(text) for rx in (kits.BAD,kits.RISK,kits.COUNT,kits.VARIANT,kits.SIGNAL,DEFECT,SALES))
        or re.search(r"\b(?:комплект|набор|связка|сборка|компьютер|пк)\b|кулер|радиатор|коробка|переходник|крышка|заглушка",title)
        or re.search(r"\b(?:в комплекте (?:есть |отдам |идет |также |с )?(?:проц|память|кулер|xeon|epyc)|"
                     r"с процессором|процессор (?:в комплекте|в подарок))|\+\s*(?:xeon|epyc|[еe]5)",desc)
        or any(int(m[1].replace(" ",""))!=price for m in kits.RUB.finditer(desc))):
        return None
    category = item.get("category")
    if category=="cpu":
        keys = cpu_keys(title)
        if (len(keys)==1 and cpu_keys(text)==keys and not DUAL.search(text)
            and re.search(r"xeon|epyc|[eе]5|процессор",title)
            and not re.search(r"\bплата|материнск|кулер|процессоры|для (?:amd|intel|xeon|epyc)|ddr[34]",title)
            and not kits.RAM.search(title) and not board_keys(title)):
            return next(iter(keys))
    elif category=="board":
        keys = board_keys(title)
        if (len(keys)==1 and board_keys(text)==keys and not cpu_keys(text)
            and not kits.RAM.search(title) and not re.search(r"комплектом|с проц|процессор в подарок",desc)):
            return next(iter(keys))
    elif category=="ram":
        amounts = {int(re.match(r"\d+",m)[0]) for m in kits.RAM.findall(title)}
        if (len(amounts)==1 and not kits.RAM_KIT.search(text)
            and not re.search(r"количество модулей в комплекте:\s*(?:[2-9]|\d{2})",attr)
            and not re.search(r"комплект|набор|пара\b|планки|модули|две\s+по",text)):
            return ram_key(title, text+" "+attr, next(iter(amounts)))


def basket(item):
    """Resolve only positively identified components. Keep the rest grouped."""
    import avito_kits as kits
    title = kits.normalize(item["title"])
    desc = kits.normalize(item["detail"].get("description"))
    if any(r.search(title+" "+desc) for r in (DEFECT,kits.VARIANT,kits.SIGNAL)):
        return {}
    if re.search(r"за (?:одну?|1|планку|шт)|по отдельности|поштучно",title):
        return {}
    result = {}
    keys = cpu_keys(title)
    pair = PAIR.search(title)
    if (len(keys)==1 and cpu_keys(desc)<=keys and (pair or not DUAL.search(title+" "+desc))
            and not re.search(r"\b(?:без|один|1|под два|на два|для двух|под 2|на 2|для 2)\s+(?:проц|cpu|xeon|epyc)",title+" "+desc)):
        result[next(iter(keys))] = 2 if pair else 1
    boards = board_keys(title)
    if len(boards)==1 and board_keys(desc)<=boards and not re.search(r"без (?:платы|материнки)",desc):
        result[next(iter(boards))] = 1
    qty, size = module_pack(title, item["detail"])
    if qty and not re.search(r"без (?:памяти|озу|ram)|доплат|опционально",desc):
        key = ram_key(title, title+" "+desc, size)
        if key:
            result[key] = qty
            if item["family"]=="Набор памяти":
                return result
    if result:
        result["rest_of_lot"] = 1
    return result


def references(db, run, start):
    """Latest paired observation, discarded if superseded by a changed card."""
    from datetime import datetime
    from avito_kits import normalize
    used = set()
    latest = {}
    prices = defaultdict(list)
    authors = defaultdict(set)
    sql = """SELECT s.run,s.id,s.at,s.data,d.at,d.data,
             EXISTS (SELECT 1 FROM kits k WHERE k.run=s.run AND k.id=s.id)
             FROM seen s LEFT JOIN details d USING(run,id)
             WHERE s.run<=? AND s.at>=?
             ORDER BY s.at DESC,s.run DESC,s.target"""
    for _, lid, at, raw, read_at, info, kit in db.execute(sql,(run,start.date().isoformat())):
        if lid in used:
            continue
        item = json.loads(raw)
        identity = (normalize(item.get("title")),item.get("price"),item.get("category"))
        if (kit or latest.setdefault(lid,identity)!=identity or item.get("mixed") or item.get("seller_issue")
            or item.get("category") not in ("cpu","ram","board")):
            used.add(lid)
            continue
        if not info:
            continue
        used.add(lid)
        if datetime.fromisoformat(at)<start or datetime.fromisoformat(read_at)<start:
            continue
        detail = json.loads(info)
        profile = standalone(item,detail)
        if not profile:
            continue
        prices[profile].append(item["price"])
        name = detail.get("author") or item.get("author")
        if isinstance(name,str) and name.strip():
            authors[profile].add(" ".join(name.casefold().split()))
    return {key:dict(n=len(v),names=len(authors[key]),median=median(v),
                     bounds=[min(v),max(v)] if len(v)>=3 and len(authors[key])>=3 else None)
            for key,v in sorted(prices.items())}


def report(db):
    from datetime import datetime,timedelta
    import avito_kits as kits
    run = db.execute("SELECT max(run) FROM kits").fetchone()[0]
    end = db.execute("""SELECT max(at) FROM (
        SELECT max(at) AS at FROM kits WHERE run=?
        UNION ALL SELECT max(at) FROM seen WHERE run=?
        UNION ALL SELECT max(at) FROM details WHERE run=?)""",(run,run,run)).fetchone()[0] if run is not None else None
    rows = list(kits.snapshot(db, run)) if run is not None else []
    reasons = Counter(x["reason"] for x in rows)
    start = datetime.fromisoformat(end)-timedelta(days=7) if end else None
    profiles = references(db,run,start) if run is not None else {}
    prices = {key:v["bounds"] for key,v in profiles.items() if v["bounds"]}
    observed_cpu = {k:v for k,v in profiles.items() if k.startswith(("E5-","EPYC-"))}

    def valuations(items):
        estimates = []
        for x in items:
            if not x["whole"] or not 0<x["price"]<=150000:
                continue
            parts = basket(x)
            if not parts:
                continue
            cpu = next((k for k in parts if k.startswith(("E5-","EPYC-"))),None)
            estimates.append(dict(cpu=cpu,parts=parts,matched=sorted(parts.keys() & prices.keys()),
                                  **evaluate(x["price"],parts,parts,prices)))
        return estimates

    # A partial current scan may omit almost the entire previous inventory.
    history = {}
    if rows:
        runs = db.execute("SELECT DISTINCT run FROM kits WHERE at>=? ORDER BY run DESC",
                          (start.date().isoformat(),))
        for (r,) in runs:
            for item in (rows if run==r else kits.snapshot(db,r)):
                if datetime.fromisoformat(item["at"])>=start:
                    history.setdefault(item["id"],item)
    estimates = valuations(rows)
    historical = valuations(history.values())
    return dict(run=run, kits=len(rows), whole=sum(x["whole"] for x in rows),
                reasons=dict(reasons), exploratory=True, observed_cpu=observed_cpu,
                estimates=estimates, with_reference=sum(e["cpu"] in prices for e in estimates),
                profiles=profiles, window_days=7, end=end,
                history=dict(kits=len(history),whole=sum(x["whole"] for x in history.values()),
                             estimates=historical,matched=sum(bool(x["matched"]) for x in historical)))
