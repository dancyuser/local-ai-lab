"""Observed component asks, kept separate from live candidates and the purchase ledger."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from html import escape
import json
import re
from statistics import median, quantiles

from avito_price_audit import PATTERNS, historical_reason, avito_link
from avito_target_resolution import category_for


def evidence(body,attributes,author):
    """Local-only display-name proxy. Never serialize author, raw text or contact data."""
    name=" ".join(str(author or "").partition("\n")[0].casefold().split())
    text=(body or "").casefold().translate(str.maketrans("aceopx","асеорх"))
    state=re.search(r"(?mi)^состояние:\s*(новое|б/у)\s*$",attributes or "")
    text=re.sub(r"предоплата или оплата по факту|без предоплаты","",text)
    restricted=bool(re.search(
        r"\b(?:под заказ|предзаказ|предоплат\w*|"
        r"не проверял\w*|не тестировал\w*|только обмен|без проверки|плавает цена)\b",text))
    whole=bool(re.search(r"\bза (?:пару|обе|две|весь комплект)\b",text))
    return dict(name=name,whole=whole,state=state[1].casefold() if state else "не указано",
                restricted=restricted,has_description=bool((body or "").strip()))


def summarize(items):
    names=defaultdict(list)
    for item in items:
        if item["name"]:
            names[item["name"]].append(item["price"])
    prices=[x["price"] for x in items]
    def value(subset):
        return median(subset) if subset else None
    q=quantiles(prices,n=4,method="inclusive") if len(prices)>=5 else [None]*3
    current=[x["price"] for x in items if x["tier"] in ("strict","promising")]
    return dict(n=len(prices),tiers=Counter(x["tier"] for x in items),
                minimum=min(prices),q1=q[0],median=median(prices),q3=q[2],maximum=max(prices),
                current_n=len(current),current_median=value(current),
                working=sum(x["condition"]=="working" for x in items),
                names=len(names),unknown_name=sum(not x["name"] for x in items),
                largest_name=max(map(len,names.values()),default=0),
                by_name=value([median(v) for v in names.values()]),
                cap_hits=prices.count(150000),
                wear={state:dict(n=len(values),median=value(values))
                      for state in ("новое","б/у","не указано")
                      if (values:=[x["price"] for x in items if x["state"]==state])})


def usable(r,detail,end):
    if (not detail.get("has_description") or detail.get("restricted") or r.get("pending",True)
            or r.get("attribute_conflict") or r.get("risk_hint") or not avito_link(r.get("url"))):
        return False
    try:
        read=datetime.fromisoformat(r["detail_at"])
        seen=datetime.fromisoformat(r["last_seen"])
        changed=r.get("price_changed_at")
        if changed and datetime.fromisoformat(changed)>min(read,seen):
            return False
        if not (end-timedelta(days=30)<=min(read,seen)<=max(read,seen)<=end):
            return False
    except (KeyError,TypeError,ValueError):
        return False
    from avito_catalog import seller_issue
    facts=r.get("offer_facts") or {}
    return (not seller_issue(r) and not facts.get("defect")
            and facts.get("condition") in ("working","unknown")
            and not (r["region"]=="rf" and facts.get("delivery_refused")))


def build(records,catalog,details):
    end=datetime.fromisoformat(catalog["at"])
    index={r["id"]:r for r in catalog["rows"]}
    if len(index)!=len(catalog["rows"]):
        raise ValueError("Duplicate catalog ID")
    groups=defaultdict(list)
    kits=[]
    for r in records:
        lid=r["id"]
        row=index.pop(lid,None)
        if not row:
            raise ValueError("Missing or duplicate observation")
        detail=details.get(lid,{})
        if row["tier"]=="excluded" or not usable(r,detail,end):
            continue
        item=dict(id=lid,tier=row["tier"],title=r["title"],price=r["last_price"],region=r["region"],
                  condition=row["condition"],url=r["url"],seen=r["last_seen"],state=detail["state"])
        lot=r.get("catalog_lot")
        if lot:
            if lot.get("lot_price") and lot["lot_price"]==item["price"] and not lot.get("warnings"):
                kits.append(dict(item,parts=lot["parts"]))
            continue
        target=r.get("target")
        if (detail.get("whole") or not r.get("matched") or target not in PATTERNS or category_for(target)!=r.get("category")
                or re.search(r"gaming box|egpu|в корпусе \d|ekwb|под водоблок|на воде",r["title"],re.I)
                or historical_reason(r,PATTERNS[target])!="observation"):
            continue
        groups[target].append(dict(item,name=detail["name"]))
    if index:
        raise ValueError("Incomplete observations")
    result=[]
    for target,items in groups.items():
        summary=summarize(items)
        for item in items:
            del item["name"]
        result.append(dict(model=target,category=category_for(target),**summary,
                           sources=sorted(items,key=lambda x:x["price"])))
    result.sort(key=lambda g:(["gpu","ram","cpu","board","ssd"].index(g["category"]),-g["n"],g["model"]))
    return dict(at=catalog["at"],review_only=True,total=len(catalog["rows"]),groups=result,
                sources=sum(group["n"] for group in result),kits=sorted(kits,key=lambda x:x["price"]))


def aggregate(data):
    """Only model keys from the internal registry, dates and numerical summaries leave the local report."""
    return dict(at=datetime.fromisoformat(data["at"]).isoformat(),total=data["total"],sources=data["sources"],
                review_only=True,unit="RUB",window_days=30,price_cap=150000,
                units="One advertised component per ID. Kits excluded. No delivery fees.",
                models={g["model"]:{k:g[k] for k in ("n","tiers","q1","median","q3","current_n",
                        "current_median","working","names","unknown_name","largest_name","by_name","cap_hits","wear")}
                        for g in data["groups"] if g["model"] in PATTERNS and g["n"]>=5})


def money(value):
    if value is None:
        return "—"
    return f"{value:,.0f}".replace(","," ")


def render(data):
    from avito_catalog import LABELS
    def source(x):
        state="есть заявление об исправности" if x["condition"]=="working" else "исправность не подтверждена"
        return (f'<a rel="noreferrer" href="{escape(x["url"])}">{escape(x["title"])}</a>'
                f'<small>{LABELS[x["tier"]]} · {escape(x["seen"][:10])} · '
                f'{"СПб" if x["region"]=="spb" else "РФ"} · {escape(x["state"])} · {state}</small>')
    counts=Counter()
    for g in data["groups"]:
        counts.update(g["tiers"])
    out=["""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Цены компонентов</title>
<style>body{font:16px/1.45 system-ui;color:#17384b;background:#f6f8f9;margin:3%}a{color:#006761}
table{width:100%;border-collapse:collapse;background:white;margin-bottom:1.4em}td,th{padding:.65em;border-bottom:1px solid #dae2e5;text-align:right;vertical-align:top}
th{background:#17384b;color:white}td:first-child,th:first-child{text-align:left}small{display:block;color:#506875}
details{text-align:left}summary{cursor:pointer;color:#006761}h2{margin-top:2em}p{max-width:92ch}section{overflow-x:auto}</style>
<a href="catalog.html">Все объявления</a> · <a href="#kits">Цены наборов</a><h1>Ориентиры по компонентам</h1>""",
         f'<p>{escape(data["at"])} · из {data["total"]} ID для сравнения отдельных компонентов подошло {data["sources"]}. '
         f'Строгий отбор и перспективные — {counts["strict"]+counts["promising"]}, '
         f'ожидают обновления — {counts["reread"]}, архив — {counts["archive"]}.</p>',
         '<p>Цены предложения в рублях до 150 000 без доставки за последние 30 дней или доступную часть периода. '
         'Один последний снимок на ID. Исторические цены не подтверждают наличие. '
         'Модель и цена прошли фильтр, исправность может быть неизвестна. Диапазон — средние 50% цен при пяти и более ID. '
         'В столбце «По именам» у каждого отображаемого имени один голос по его медиане. Возможны однофамильцы и несколько имён одного магазина. '
         'В столбце «Свежее» учитываются строгие и перспективные на момент снимка. Раскройте строку для проверки первоисточников.</p>']
    categories=dict(gpu="Видеокарты",cpu="Процессоры",board="Материнские платы",ram="Память за один модуль",ssd="Накопители")
    last=None
    for g in data["groups"]:
        if g["category"]!=last:
            if last:
                out.append("</table></section>")
            last=g["category"]
            out.append(f'<h2>{categories[last]}</h2><section><table><tr><th>Модель и источники<th>ID<th>Архив<th>Медиана<th>25–75%<th>По именам<th>Свежее')
        band=f'{money(g["q1"])}–{money(g["q3"])}' if g["n"]>=5 else "мало данных"
        out.append(f'<tr><td><details><summary>{escape(g["model"])}</summary><p>Заявлена исправность у {g["working"]} из {g["n"]}. '
                   f'У верхнего лимита цены — {g["cap_hits"]}.</p>')
        for wear,stats in g["wear"].items():
            out.append(f'<p>{escape(wear)} · {stats["n"]} ID · медиана {money(stats["median"])}</p>')
        for x in g["sources"]:
            out.append(f'<p>{money(x["price"])} ₽ · {source(x)}</p>')
        out.append(f'</details><td>{g["n"]}<td>{g["tiers"].get("archive",0)}<td><b>{money(g["median"])}</b>'
                   f'<td>{band}<td>{money(g["by_name"])}<small>{g["names"]} имён</small>'
                   f'<td>{money(g["current_median"])}<small>{g["current_n"]} ID</small>')
    if last:
        out.append("</table></section>")
    out.append(f'<h2 id="kits">Наборы с итоговой ценой · {len(data["kits"])}</h2>'
               '<p>Состав различается. Цена относится ко всему набору. Исправность компонентов, объём и совместимость требуют отдельной проверки.</p>'
               '<table><tr><th>Объявление<th>Распознанный состав<th>За набор')
    for x in data["kits"]:
        parts=", ".join(" ".join(filter(None,[p["name"],p["model"],f'×{p["quantity"]}' if p["quantity"] else ""])) for p in x["parts"])
        out.append(f'<tr><td>{source(x)}<td>{escape(parts)}<td>{money(x["price"])}')
    return "".join(out)+"</table></html>"


def publish(records,catalog,details,write):
    data=build(records,catalog,details)
    write("orientation.html",render(data))
    write("orientation.json",json.dumps(data,ensure_ascii=False,indent=2))
    write("price-summary.json",json.dumps(aggregate(data),ensure_ascii=False,indent=2))
