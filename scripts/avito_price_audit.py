"""Read-only audit of a preliminary.jsonl snapshot. Prices are asking prices.

Example: python scripts/avito_price_audit.py 3090-24
For other products pass --title with an exact model and variant regex.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta
from html import escape
from urllib.parse import urlsplit
import json
from pathlib import Path
import re
from statistics import median


def gpu_title(model, capacity):
    return rf"\brtx[\s-]*{model}\b(?![\s-]*(?:ti|super|mobile|laptop)\b).*\b{capacity}\s*(?:gb|гб|g)\b"


MODELS = {"3090-24": gpu_title(3090, 24), "3060-12": gpu_title(3060, 12)}
for model, size in [(r"4060\s*ti",16),(r"5060\s*ti",16),("a5000",24),("a4000",16),
                    ("a4500",20),("a6000",48),(r"4000\s*ada",20)]:
    key = model.replace(r"\s*", "")
    target = "4000-ada" if key=="4000ada" else key if key.startswith("a") else f"{key}-{size}"
    MODELS[target] = gpu_title(model,size)
# Family queries are not price groups. Keep generation, series and suffix.
for model in ("1620","1630","1650","1660","1680","2620","2630","2640","2650","2660",
              "2666","2667","2670","2673","2678","2680","2682","2683","2690","2695",
              "2696","2697","2698","2699"):
    for gen in (3,4):
        prefix = r"(?:xeon\s+)?[eе]5[\s-]*"
        if model.startswith("26"):
            prefix = r"(?:[eе]5[\s-]*|xeon\s+)"
        MODELS[f"e5-{model}v{gen}"] = rf"\b{prefix}{model}[\s-]*[vв]{gen}\b"
for cpu in ("7302p","7f52","7413","7252","7262","7282","7302","7303","7303p","7313",
            "7313p","7402","7402p","7443p","7452","7502p","7543p","7642","7f32","7k62","7f72","7643","7r32","7d12","74f3","75f3","7713","7663","7251","7261","7351p","7713p","7352","7443","7543"):
    MODELS[cpu] = rf"\bepyc\s*{cpu}\b" + (r"(?![\s-]*p\b)" if not cpu.endswith("p") else "")
for cpu in ("5820k","5930k","5960x","6800k","6850k","6900k","6950x"):
    MODELS["i7-"+cpu] = rf"\bi7[\s-]*{cpu}\b"
for size in (16,32):
    MODELS[f"v100-pcie-{size}"] = (
        rf"^(?=.*\bv100\b)(?=.*\bpci[- ]?e\b)(?!.*\bsxm)(?=.*\b{size}\s*(?:gb|гб|g)\b)")
for board in ("h11ssl","h12ssl"):
    MODELS[board+"-i"] = rf"\b{board}[- ]?i\b"
for gb, speed in ((64,2133),(64,2400),(64,2666),(64,2933),(64,3200),(32,2133),(16,2133),(16,2400),(16,2666),(16,2933),(16,3200),(32,2400),(32,2666),(32,2933),(32,3200)):
    MODELS[f"rdimm-{gb}-{speed}"] = (
        rf"^(?=.*\bddr[- ]?4\b)(?=.*\b(?:rdimm|r[eе]g(?:istered)?)\b)(?=.*\b[eе][cс][cс]\b)"
        rf"(?=.*\b{gb}\s*(?:gb|гб|g)\b)(?=.*\b{speed}(?:mhz|мгц)?\b)")
for tb in (1,2,4):
    MODELS[f"kc3000-{tb}"] = rf"^(?=.*\bkc3000\b)(?=.*\b{tb}\s*(?:tb|тб)\b)(?!.*\b(?!{tb}\s*(?:tb|тб)\b)\d+\s*(?:tb|тб|gb|гб)\b)"
SSD_MODELS = {"990-2tb": r"samsung\s+990[ -]?pro", "980-2tb": r"samsung\s+980[ -]?pro",
              "sn850x-2tb": r"(?:wd(?:[ _-]?black)?|western digital)\s+sn[ -]?850x"}
for key, sku in SSD_MODELS.items():
    MODELS[key] = (rf"^(?=.*\b{sku}\b)(?=.*\b2\s*(?:tb|тб)\b)"
                   r"(?!.*(?:\b(?:oem|р[еи]плик[аи]|аналоги?|не оригинал|неоригинал|копи[ия]|подделка|корпус|бокс)\b|и другие|на выбор))"
                   r"(?!.*\b(?!2\s*(?:тб|tb)\b)\d+\s*(?:tb|тб|gb|гб)\b)")
for part in ("mta18asf4g72pdz-2g9","m393a1k43db2-cwe"):
    MODELS[part] = rf"\b{part}\b"
# Keep load-reduced memory separate from standard RDIMM pricing. This
# designation is supplied by verified structured attributes in enrich().
for gb in (32,64):
    for speed in (2133,2400,2666,2933,3200):
        MODELS[f"lrdimm-{gb}-{speed}"] = rf"\bDDR4 load-reduced ECC {gb}GB {speed}\b"
for variant in ("8m", "8m-f", "qd4", "bd4", "tf"):
    MODELS[f"huananzhi-x99-{variant}"]=rf"\bhuananzhi\s+[xх]99[ -]?{variant}\b(?![- ]*(?:f\b|plus|pro|gaming|[a-z]\b)|-)"
for variant in ("x10drh-c", "x10sri-f", "x10srl-f", "x10srw-f", "x10dri", "x10dri-t", "x10dai", "x10drw-i", "x10drw-it"):
    MODELS["supermicro-"+variant]=rf"\bsupermicro\s+{variant}\b(?!-)"
for variant, name in (("titanium",r"(?:titanium|ti)"),("m-plus",r"m[ -]?plus"),("m-g",r"m[ -]?g")):
    for suffix in ("","plus","argb"):
        tail = r"[\s-]*"+suffix if suffix else ""
        key = f"jginyue-x99-{variant}-d4" + ("-"+suffix if suffix else "")
        MODELS[key] = rf"\bjginyue\s+[xх]99[\s-]*{name}[\s-]*d4{tail}\b(?![- ]*(?:plus|pro|argb|v\d)|-)"
MODELS["szmz-x99s-d4-plus"]=r"^szmz x99s d4 plus$"
MODELS["machinist-x99-pr8-h"]=r"^machinist x99 pr8-h$"
MODELS["msi-x99a-raider"]=r"\bmsi\s+x99a\s+raider\b"
MODELS["atermiter-v205"]=r"\batermiter\s+[xх]99[ -]?v205\b"
MODELS.update({"krpa":r"\bkrpa-u16\b","romed8":r"\bromed8-2t\b","mz32":r"\bmz32-ar0\b",
               "z10pa":r"\bz10pa-d8\b","zx-du":r"\bzx\s*du99d4\b","mr9d":r"\bx99[- ]*mr9d\b",
               "x99-f8":r"\bx99[- ]*f8\b(?![- ]*(?:d|plus|pro|gaming)\b)"})
SUSPECT = re.compile(
    r"\b(?:как|аналог|уровня|вместо)\s+(?:geforce\s+)?rtx\b|"
    r"обмен|скупк|куплю|выкуп|предзаказ|под заказ|ремонт|разбор|неисправ|не рабоч|"
    r"запчаст|коробк|райзер|охлаждени|водоблок|вентилятор|термопроклад|радиатор|"
    r"шлейф|кабель|муляж|аренд|залог|рассроч|за шт|комплект|лот\b|набор|"
    r"несколько|на выбор|от\s*\d|[2-9]\s*шт|в сборе|игровой пк|ноутбук|laptop|mobile|"
    r"\b[2-9]\s*[xх×*]\s*|\+|[/,]\s*(?:rtx\s*)?\d{4}\b", re.I)


PATTERNS = {key: re.compile(pattern, re.I) for key, pattern in MODELS.items()}
DASHES = str.maketrans("‐‑‒–—−", "------")


def normalized(title):
    return (title or "").translate(DASHES)


def ambiguous(title):
    # Ventus fan-count suffixes are part of a board name. A separate
    # multiplier elsewhere still disqualifies a lot.
    clean = re.sub(r"\bi7[- ]?(?:5960|6950)x\b", "i7Extreme", title, flags=re.I)
    if re.search(r"\brtx", title, re.I):
        clean = re.sub(r"\bventus\s+[23]x\b", "Ventus", title, flags=re.I)
    return (re.search(r"\b(?:без\s+(?:чипа|гпу|gpu)|нерабоч\w*|не\s+включается|донор\w*|сгорел\w*)\b", title, re.I)
            or SUSPECT.search(clean) or re.search(r"\b[xх×*]\s*[2-9]\b",clean,re.I) or len(re.findall(r"\brtx[\s-]*\w+",title,re.I))>1
            or len(set(re.findall(r"\b(\d+)\s*(?:gb|гб|g)\b",title,re.I)))>1
            or len(set(re.findall(r"\b(?:16|26)\d\d[\s-]*[vв][1-4]\b",title,re.I)))>1
            or len(set(re.findall(r"\b(?:2133|2400|2666|2933|3200)(?=mhz|мгц|\b)",title,re.I)))>1
            or re.search(r"(?:[vв][34]\s*[/,]\s*[vв]?[34]|\b(?:es|qs|sxm\w*|lrdimm|udimm))\b",title,re.I)
            or re.search(r"\b(?:[2-9]|\d{2,})\s*(?:шт|[xх×*]\s*\d+)",clean,re.I)
            or re.search(r"\b(?:3060|3090)\b.*\b(?:ti|super|max[- ]?q)\b", title, re.I)
            or len(set(re.findall(r"\b(?:16|26)\d\d(?=[vв]|\b)",title,re.I)))>1
            or re.search(r"\b(?:16|32|64)\s*[xх×*]\s*[2-9]\b",title,re.I))


def exact_targets(title):
    """Return exact model groups only. Callers must reject multiple matches."""
    title = normalized(title)
    if ambiguous(title):
        return set()
    return {key for key, pattern in PATTERNS.items() if pattern.search(title)}


def reason(row, title_pattern):
    return _check(row,title_pattern,history=False)


def historical_reason(row,title_pattern):
    """Validate an observed asking price. A positive result has no purchase status."""
    return _check(row,title_pattern,history=True)


def _check(row,title_pattern,*,history):
    title = normalized(row.get("model_title") or row.get("title"))
    facts = row.get("offer_facts") or {}
    intent = row.get("offer_type") or {}
    price = row.get("last_price")
    if not history and row.get("status") != "в выдаче":
        return "inactive"
    if row.get("region")=="rf" and facts.get("delivery_refused"):
        return "delivery_refused"
    if row.get("attribute_conflict"):
        return "attribute_conflict"
    if not title_pattern.search(title):
        return "model_unconfirmed"
    if ambiguous(title) or len(exact_targets(title)) > 1:
        return "ambiguous_title"
    if row.get("pending", True) or not row.get("detail_at") or intent.get("source") != "detail":
        return "missing_detail"
    if not row.get("url") or type(price) is not int or not 0 < price <= 150000:
        return "missing_source_or_price"
    states=("working","unknown") if history else ("working",)
    if row.get("risk_hint") or facts.get("condition") not in states or facts.get("defect"):
        return "condition_unconfirmed"
    if (row.get("catalog_lot") or row.get("catalog_multi")
            or intent.get("kind") != "product" or facts.get("composition") != "product"
            or row.get("category") in {"system", "accessory", "bundle"}
            or row.get("kit_hint") or facts.get("contains_bundle")
            or facts.get("quantity") not in (None, 1) or intent.get("options")
            or any((qty or 0)>1 for qty in (facts.get("mentions") or {}).values())
            or facts.get("price_basis") not in (None, "за штуку")):
        return "lot_or_intent"
    for amounts in (row.get("price_hints"), intent.get("prices"), facts.get("prices")):
        if amounts and amounts != [price]:
            return "conflicting_prices"
    return "observation" if history else "candidate"


REASONS = {
    "delivery_refused":"Продавец отказался от доставки в описании",
    "attribute_conflict":"Характеристики противоречат названию",
    "candidate":"Кандидат", "inactive":"Нет актуальной выдачи", "model_unconfirmed":"Не подтверждена модель",
    "ambiguous_title":"Неоднозначный заголовок", "missing_detail":"Нет разбора карточки",
    "missing_source_or_price":"Нет источника или цены в бюджете", "condition_unconfirmed":"Состояние не подтверждено",
    "lot_or_intent":"Состав или назначение не подходит", "conflicting_prices":"Цена неоднозначна",
    "unsupported":"Для группы нет точного правила", "unmatched":"Нет совпадения",
    "stale_detail":"Карточка старше суток или цена обновилась после чтения",
}


def avito_link(url):
    try:
        parsed = urlsplit(url or "")
        host = parsed.hostname or ""
        return parsed.scheme=="https" and (host=="avito.ru" or host.endswith(".avito.ru"))
    except ValueError:
        return False


def compare(rows, now, *, extra_patterns=None):
    """One row per qualified ID. Only pool exact variants with recent card evidence."""
    end = datetime.fromisoformat(now)
    patterns = {**PATTERNS, **extra_patterns} if extra_patterns else PATTERNS
    groups = {}
    for row in rows:
        target = row.get("target") or row["query"]
        region = row["region"]
        group = groups.setdefault((target,region),dict(target=target,region=region,counts=Counter(),sources=[]))
        refused = bool((row.get("offer_facts") or {}).get("delivery_refused"))
        if region == "rf" and refused:
            decision = "delivery_refused"
        elif not row.get("matched"):
            decision = "unmatched"
        elif row.get("kit_hint") or row.get("category")=="bundle":
            decision="lot_or_intent"
        elif target not in patterns:
            decision = "unsupported"
        else:
            decision = reason(row,patterns[target])
        if decision=="candidate":
            if not avito_link(row["url"]):
                decision="missing_source_or_price"
            else:
                try:
                    read = datetime.fromisoformat(row["detail_at"])
                    changed = datetime.fromisoformat(row["price_changed_at"]) if row.get("price_changed_at") else read
                    if not end-timedelta(hours=24)<=read<=end or changed>read:
                        decision="stale_detail"
                except (TypeError,ValueError):
                    decision="stale_detail"
        source = {k:row.get(k) for k in ("id","url","title","last_price","last_seen","detail_at",
                                         "rating","reviews","delivery","price_changed_at","model_title","attribute_conflict")}
        facts=row.get("offer_facts") or {}
        group["sources"].append(dict(source,decision=decision,delivery_refused=refused,
            model_basis=row.get("model_basis") or "title",condition_evidence=facts.get("condition_evidence"),
            condition_claim=facts.get("condition_claim"),original_target=row.get("original_target",row.get("target"))))
        group["counts"][decision]+=1
    for group in groups.values():
        sources=group["sources"]
        sources.sort(key=lambda s:(s["decision"]!="candidate",s["last_price"] or 0))
        prices=[s["last_price"] for s in sources if s["decision"]=="candidate"]
        group["candidate_median"]=median(prices) if len(prices)>=3 else None
    return dict(at=now,review_only=True,groups=[groups[k] for k in sorted(groups)])


def render(report):
    html=['<!doctype html><html lang=ru><meta charset=utf-8><title>Сопоставимые предложения</title>',
          '<style>body{font:16px/1.55 system-ui;margin:4%;color:#163855}summary{cursor:pointer;padding:10px}'
          'details{border-bottom:1px solid #ccc}li{margin-bottom:6px}</style>',
          '<h1>Сопоставимые предложения</h1><a href="search-prices.html">Предварительные цены</a>',
          f'<p>{escape(report["at"])} · выдача и карточки за 24 часа · до 150 000 ₽. '
          'Медиана по группам от трёх кандидатов. Состояние по описанию продавца. '
          'Проверьте комплектацию, рейтинг и доставку перед покупкой.</p>']
    review = [s for group in report["groups"] for s in group["sources"]
              if s["decision"]=="condition_unconfirmed" and s.get("condition_claim")=="positive_description"]
    if review:
        html.append(f"<details><summary>Проверить работоспособность · {len(review)}</summary>"
                    "<p>Есть оценка состояния, но её недостаточно для включения в медиану. Сверьте дату и состав.</p><ol>")
        for item in review:
            title=escape(item["title"] or "")
            if avito_link(item["url"]):
                title=f'<a href="{escape(item["url"])}">{title}</a>'
            html.append(f'<li>{title} · {escape(str(item["last_price"]))} ₽')
        html.append("</ol></details>")
    for group in report["groups"]:
        m=group["candidate_median"]
        area="СПб" if group["region"]=="spb" else "РФ"
        html.append(f'<details><summary>{escape(group["target"])} · {area} · кандидатов '
                    f'{group["counts"].get("candidate",0)} из {len(group["sources"])} · медиана '
                    f'{str(m)+" ₽" if m is not None else "—"}</summary><ol>')
        for source in group["sources"]:
            title=escape(str(source["title"] or source["id"]))
            if avito_link(source["url"]):
                title=f'<a href="{escape(source["url"])}">{title}</a>'
            price=source["last_price"]
            html.append(f'<li>{title} · {str(price)+" ₽" if price else "—"} · '
                        f'{REASONS[source["decision"]]} · {escape(str(source["last_seen"]))}</li>')
        html.append("</ol></details>")
    return "".join(html)+"</html>"


def audit(rows, query, pattern):
    matcher = re.compile(pattern, re.I)
    result = {}
    for row in rows:
        if (row.get("target") or row["query"]) != query:
            continue
        group = result.setdefault(row["region"], {"sources": [], "counts": Counter()})
        decision = reason(row, matcher)
        group["counts"][decision] += 1
        source = {k: row.get(k) for k in ("id", "url", "title", "last_price", "last_seen", "detail_at")}
        group["sources"].append(dict(source, decision=decision))
    for group in result.values():
        prices = [s["last_price"] for s in group["sources"] if s["decision"] == "candidate"]
        group["candidate_median"] = median(prices) if len(prices) >= 3 else None
    return dict(query=query, title_pattern=pattern, review_only=True, regions=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--title")
    parser.add_argument("--input", type=Path,
                         default=Path(__file__).resolve().parents[1] / "private/avito/preliminary.jsonl")
    args = parser.parse_args()
    pattern = args.title or MODELS.get(args.query)
    if not pattern:
        parser.error("--title is required for this query")
    with args.input.open(encoding="utf-8") as stream:
        print(json.dumps(audit(map(json.loads, stream), args.query, pattern), indent=2))
