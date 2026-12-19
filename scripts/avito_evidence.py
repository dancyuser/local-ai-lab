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
    form = fields.get("форм-фактор")
    if record.get("category")!="ram" or not form:
        return record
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
