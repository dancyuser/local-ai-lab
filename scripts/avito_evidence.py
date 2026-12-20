"""Cross-check detail attributes. Never infer functionality from used/new flags."""
import re

GPU = re.compile(r"\b(rtx|gtx)[ -]*(\d{4})\s*(ti|super)?\b", re.I)
SIZE = re.compile(r"\b(\d+)\s*(?:gb|гб|g|гиг(?:а|ов)?)\b", re.I)
CPU = re.compile(r"\b(?:[еe]5[- ]*|xeon\s+)((?:16|26)\d\d)[ -]*[vв]([34])\b",re.I)


# Canonicalize visually mixed letters only in tokens for hardware identification.
LATIN = str.maketrans("авекмнорстухі‐‑–—","abekmhopctyxi----")
SKU = re.compile(r"\b(?:mta[a-z0-9]{8,}-[a-z0-9]+|hma[a-z0-9]{7,}-[a-z0-9]+|ct64g4[a-z0-9]+\.[a-z0-9]+|nt32ga72[a-z0-9]+-[a-z0-9]+|m386[a-z0-9]{6,}-[a-z0-9]+|m39[3a][a-z0-9]{6,}-[a-z0-9]+|ksm[a-z0-9]{4,}/[a-z0-9]+)\b")
SPEED = re.compile(r"\b(2133|2400|2666|2933|3200)(?:mhz|мгц)?\b")
EPYC = re.compile(r"\bepyc\s*([479][a-z0-9]\d\d(?:px|p)?)\b")


def memory_identity(title, fields, body):
    """Require a unique repeated part number and an explicit single-module specification."""
    if fields.get("количество модулей в комплекте")!="1":
        return
    name=title.casefold().translate(LATIN)
    lead=(body or "")[:320].casefold().replace("мгц","mhz").replace("гб","gb").translate(LATIN)
    codes=set(SKU.findall(name))
    code=fields.get("код производителя","").translate(LATIN)
    form=fields.get("форм-фактор")
    # A generic DIMM label alone does not establish a registered module.
    # Require an explicit RDIMM designation next to the same part number.
    if (not codes and form=="dimm" and SKU.fullmatch(code)
            and fields.get("тип")=="ddr4" and fields.get("тактовая частота, мгц")
            and SIZE.findall(title)==[fields.get("объём одного модуля, гб")]
            and fields.get("производитель") in ("samsung","hynix","micron","kingston")
            and fields["производитель"] in name and re.search(r"\brdimm\b",lead)):
        codes={code}
        form="rdimm"
    if (not codes and form=="lrdimm" and SKU.fullmatch(code)
            and fields.get("тип")=="ddr4" and fields.get("тактовая частота, мгц")
            and SIZE.findall(title)==[fields.get("объём одного модуля, гб")]
            and fields.get("производитель") in ("samsung","hynix","micron")
            and fields["производитель"] in lead and re.search(r"\blrdimm\b",lead)):
        codes={code}
    if len(codes)!=1 or codes!=set(SKU.findall(lead)):
        return
    if code and code not in codes:
        return
    if re.search(r"\b(?:non[ -]?ecc|udimm|ddr[35])\b",name+" "+lead):
        return
    reduced=bool(re.search(r"\b(?:load[ -]?reduced|lrdimm)\b",lead))
    if not (re.search(r"\bddr4\b",lead) and re.search(r"\becc\b",lead)
            and (reduced or re.search(r"\b(?:reg(?:istered)?|rdimm)\b",lead))):
        return
    if not reduced and re.search(r"\b(?:load[ -]?reduced|lrdimm)\b",name):
        return
    if reduced and re.search(r"\brdimm\b",lead+" "+name):
        return
    sizes=set(SIZE.findall(lead))
    speeds=set(SPEED.findall(lead))
    speeds.update(re.findall(r"\bpc4-(3200)aa\b",lead))
    if len(sizes)!=1 or len(speeds)!=1:
        return
    gb,speed=next(iter(sizes)),next(iter(speeds))
    expected="lrdimm" if reduced else "rdimm"
    if gb not in ("16","32","64"):
        return
    if (not set(SIZE.findall(title))<=sizes or not set(SPEED.findall(name))<=speeds
            or fields.get("тип","ddr4")!="ddr4" or form not in (None,expected)
            or fields.get("объём одного модуля, гб",gb)!=gb or fields.get("тактовая частота, мгц",speed)!=speed):
        return
    kind="load-reduced" if reduced else "RDIMM"
    return f"{title} DDR4 {kind} ECC {gb}GB {speed}"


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
    if record.get("category")=="gpu" and len(gpu(title))==1 and len(sizes(title))==1:
        # A capacity directly after the same GPU in the seller's introduction
        # describes that card. Avoid system RAM and comparison tables.
        lead=(body or "")[:160].casefold().replace("гб","gb").translate(LATIN)
        for match in GPU.finditer(lead):
            capacity=re.match(r"\s*(\d+)\s*(?:gb|g)\b",lead[match.end():])
            if capacity and gpu(match[0])==gpu(title) and capacity[1] not in sizes(title):
                return conflict("gpu_memory")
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
    if record.get("category") in ("cpu","other"):
        chips=set(EPYC.findall(title.casefold().translate(LATIN)))
        listed=set(EPYC.findall(model.translate(LATIN)))
        if chips and (len(chips)>1 or listed and listed!=chips):
            return conflict("cpu_variant")
        if not chips and len(listed)==1 and fields.get("сокет","").startswith("sp3"):
            chip=next(iter(listed))
            if (re.fullmatch(r"amd\s+"+chip,title,re.I) and
                    set(EPYC.findall((body or "")[:150].casefold().translate(LATIN)))==listed):
                facts=record.get("offer_facts") or {}
                if facts.get("composition")=="unclear" and (record.get("offer_type") or {}).get("kind")=="product":
                    facts=dict(facts,composition="product")
                return dict(record,model_title=f"{title} EPYC {chip}",model_basis="cpu_attributes",offer_facts=facts)
    if record.get("category")=="board" and re.search(r"\bsupermicro\s+x10",title,re.I):
        # Ports and DIMM slots describe the board, not the number of boards.
        cleaned=re.sub(r"\b\d{1,2}[xх](?=rj45|ggb|(?:1|10)?gbe|ddr4|sata)", "", title,flags=re.I)
        if cleaned!=title:
            record=dict(record,model_title=cleaned,model_basis="board_ports")
    if record.get("category")=="board" and re.search(r"\b[xх]99",title,re.I):
        socket=fields.get("сокет","")
        if re.fullmatch(r"lga\s*(?:115[0156]|1200|1700)",socket):
            return conflict("board_socket")
        chip=re.search(r"\b([bhq]\d{2})\b",title,re.I)
        stated_chip=re.search(r"\b([bhq]\d{2})\b",fields.get("чипсет",""))
        if chip and stated_chip and chip[1].lower()!=stated_chip[1]:
            return conflict("board_chipset")
    if record.get("category")=="board" and model and fields.get("производитель"):
        # Require agreement of the selling title, specification and seller's description.
        if (fields.get("сокет")=="lga2011-3" and not record.get("kit_hint")
                and not record.get("matched") and not record.get("attribute_conflict")):
            for make,variant,chip,ram in (("machinist","x99 pr8-h","intel h55","ddr3"),
                                          ("szmz","x99s d4 plus","intel q87","ddr4")):
                if (fields["производитель"]==make and model==variant and fields.get("чипсет")==chip
                        and fields.get("тип поддерживаемой памяти")==ram
                        and re.fullmatch(r"(?:материнская плата )?(?:lga ?2011[ -]v?3 )?(?:"+make+r" )?"+variant,title.casefold())
                        and re.search(r"\b"+make+r"\s+"+variant+r"\b(?!-)",(body or "")[:240].casefold().translate(LATIN))):
                    return dict(record,model_title=f"{make} {variant}", model_basis="board_attributes")
        vendor = fields["производитель"]
        board = f"{vendor} {model}"
        from avito_price_audit import exact_targets
        stated=exact_targets(title)
        official=exact_targets(board)
        if stated and official and stated!=official:
            return conflict("board_variant")
        if stated and fields.get("сокет") and not re.search(r"2011[- ]?v?3",fields["сокет"]) and "x99" in title.casefold():
            return conflict("board_socket")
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
    if record.get("category")!="ram":
        return record
    module=fields.get("объём одного модуля, гб")
    if (fields.get("количество модулей в комплекте")=="1" and module and
            len(sizes(title))==1 and sizes(title)!={module}):
        return conflict("memory_capacity")
    speed=fields.get("тактовая частота, мгц")
    stated_speeds=set(SPEED.findall(title.casefold()))
    if speed and stated_speeds and speed not in stated_speeds:
        return conflict("memory_speed")
    brands=set(re.findall(r"\b(?:samsung|micron|hynix|kingston)\b",title.casefold().translate(LATIN)))
    if len(brands)>1:
        return conflict("memory_assortment")
    if form=="rdimm" and re.search(r"\b(?:load[ -]?reduced|lrdimm)\b",(body or "")[:320].casefold().translate(LATIN)):
        return conflict("memory_type")
    part_title=memory_identity(title,fields,body)
    if part_title:
        return dict(record,model_title=part_title,model_basis="part_description")
    if not form:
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
    if (gb in ("16","32","64") and speed in ("2133","2400","2666","2933","3200")
            and fields.get("тип")=="ddr4" and sizes(title)=={gb} and count=="1"
            and re.search(r"\becc\b",text) and not re.search(r"non[- ]?ecc|без ecc|\b(?:u|lr)dimm\b|\bddr[ -]?[35]",text)):
        return dict(record,model_title=f"{title} DDR4 RDIMM ECC {speed}",model_basis="memory_attributes")
    return record
