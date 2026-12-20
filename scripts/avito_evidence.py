"""Cross-check detail attributes. Never infer functionality from used/new flags."""
import re

GPU = re.compile(r"\b(rtx|gtx)[ -]*(\d{4})\s*(ti|super)?\b", re.I)
SIZE = re.compile(r"\b(\d+)\s*(?:gb|гб|g|гиг(?:а|ов)?)\b", re.I)
CPU = re.compile(r"\b(?:[еe]5[- ]*|xeon\s+)((?:16|26)\d\d)[ -]*[vв]([34])\b",re.I)


def enrich(record, attributes, body):
    if record.get("pending") or not record.get("detail_at") or not isinstance(attributes,str):
        return record
    fields = {}
    for line in re.split(r"Разместить похожее объявление", attributes, maxsplit=1)[0].splitlines():
        key, sep, val = line.partition(":")
        # Some Avito motherboard pages concatenate label and value.
        if not sep and re.match(r"^модель(?:x99|x10)",line.strip(),re.I):
            fields["модель"]=line.strip()[6:].casefold()
        if sep and val.strip():
            fields[key.strip().casefold()] = val.strip().casefold()
    title = record.get("title") or ""
    model = fields.get("модель", "")
    def conflict(reason):
        return dict(record,attribute_conflict=reason)
    def sizes(text):
        return set(SIZE.findall(text))
    def gpu(text):
        return {(a.lower(),b,c.lower()) for a,b,c in GPU.findall(text)}
    if gpu(title) and gpu(model):
        if gpu(title)!=gpu(model) or len(gpu(title))!=1:
            return conflict("gpu_variant")
        if sizes(model) and sizes(title) and sizes(model)!=sizes(title):
            return conflict("gpu_memory")
        if not sizes(title) and len(sizes(model))==1:
            if re.search(r"\b(?:mobile|laptop|ноутбук|мобильн\w*)\b",model,re.I):
                return conflict("mobile")
            return dict(record,model_title=title+" "+next(iter(sizes(model)))+"GB",model_basis="gpu_memory")
    i7 = re.compile(r"\bi7[- ]?(\d{4}[kx])\b",re.I)
    if i7.search(title) and i7.search(model) and i7.search(title)[1].lower()!=i7.search(model)[1].lower():
        return conflict("cpu_variant")
    if CPU.search(title) and CPU.search(model) and CPU.search(title).groups()!=CPU.search(model).groups():
        return conflict("cpu_variant")
    if record.get("category")=="board" and model and fields.get("производитель"):
        vendor = fields["производитель"]
        board = f"{vendor} {model}"
        from avito_price_audit import exact_targets
        if (vendor in ("huananzhi","supermicro","msi") and len(exact_targets(board))==1
                and re.fullmatch(r"материнская плата(?: "+re.escape(vendor)+r")?(?: x99)?",title,re.I)
                and ("x99" not in title.casefold() or model.startswith("x99"))
                and fields.get("сокет") in ("lga2011-3","lga2011-v3")
                and fields.get("тип поддерживаемой памяти")=="ddr4"
                and not re.search(r"процессор|xeon|комплект|вос+танов|не запуска|ремонт",body or "",re.I)):
            facts=record.get("offer_facts") or {}
            # Only clarify the object of a positive product prediction.
            if (facts.get("composition")=="unclear" and (record.get("offer_type") or {}).get("kind")=="product"
                    and not facts.get("contains_bundle") and set(facts.get("mentions",{}))=={"board"}):
                facts=dict(facts,composition="product")
            return dict(record,model_title=f"{title} {board}",model_basis="board_attributes",offer_facts=facts)
    form = fields.get("форм-фактор")
    if record.get("category")!="ram" or not form:
        return record
    if form=="lrdimm":
        gb=fields.get("объём одного модуля, гб")
        speed=fields.get("тактовая частота, мгц")
        detail=(body or "").casefold().translate(str.maketrans("мес","mec"))
        if (fields.get("тип")=="ddr4" and gb in ("32","64") and sizes(title)=={gb}
                and speed in ("2133","2400","2666","2933","3200")
                and fields.get("количество модулей в комплекте")=="1"
                and re.search(r"\becc\s+lrdimm\b",detail)
                and not re.search(r"\b(?:rdimm|udimm|reg|registered)\b|non[- ]?ecc",title+" "+detail,re.I)
                and not re.search(r"комплект|набор|одним лотом|без ecc|ddr[ -]?[35]",title+" "+(body or ""),re.I)
                and set(re.findall(r"\b(?:2133|2400|2666|2933|3200)(?=mhz|мгц|\b)",title,re.I))<={speed}
                and re.search(r"\b"+speed+r"\s*(мгц|mhz)\b",body or "",re.I)):
            return dict(record,model_title=f"{title} DDR4 load-reduced ECC {gb}GB {speed}",model_basis="lrdimm_attributes")
    if form!="rdimm":
        if re.search(r"\b(?:rdimm|reg|registered)\b",title,re.I):
            return conflict("memory_type")
        return record
    gb = fields.get("объём одного модуля, гб")
    speed = fields.get("тактовая частота, мгц")
    count = fields.get("количество модулей в комплекте")
    if count and count!="1":
        return conflict("module_count")
    if (gb and sizes(title) and sizes(title)!={gb}) or re.search(r"\b(?:lr|u)dimm\b|non[- ]?ecc",title,re.I):
        return conflict("memory_variant")
    speeds=set(re.findall(r"\b(?:2133|2400|2666|2933|3200)(?=mhz|мгц|\b)",title,re.I))
    if speed and speeds and speeds!={speed}:
        return conflict("memory_speed")
    if fields.get("тип") not in (None,"ddr4") and re.search("ddr[- ]?4",title,re.I):
        return conflict("generation")
    text = (title+" "+(body or "")).lower().translate(str.maketrans("ес","ec"))
    if (gb in ("16","32") and speed in ("2133","2400","2666","2933","3200")
            and fields.get("тип")=="ddr4" and sizes(title)=={gb} and count=="1"
            and re.search(r"\becc\b",text) and not re.search(r"non[- ]?ecc|без ecc|\b(?:u|lr)dimm\b|\bddr[ -]?[35]",text)):
        return dict(record,model_title=f"{title} DDR4 RDIMM ECC {speed}",model_basis="memory_attributes")
    return record
