"""Private per-ID offer catalogue, independent of the purchase approval flow."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

import avito_catalog_lots as lots
import avito_catalog_multi as multi
from avito_adaptive import plan
from avito_model_review import explain, UNRESOLVED
from avito_price_audit import REASONS, avito_link

LABELS = dict(strict="Строгий отбор", promising="Перспективные", lot="Комплекты",
              multi="Несколько позиций", reread="Повторное чтение", review="Ручная проверка",
              excluded="Исключены", archive="Архив")


def prepare(row, body, attributes):
    """Never reuse an old description as evidence for a changed, unread listing."""
    if row.get("pending") or not row.get("detail_at"):
        body, attributes = "", ""
    positions = multi.classify(row,body or "",attributes or "")
    lot = None if positions else lots.classify(row,body or "",attributes or "")
    review=None
    if not row.get("matched") and not lot and not positions and not row.get("pending") and row.get("detail_at"):
        review=explain(row,body or "",attributes if isinstance(attributes,str) else "")
    return dict(row,catalog_multi=positions,catalog_lot=lot,model_review=review)


def seller_issue(r):
    if r.get("region")=="rf" and r.get("delivery") is not True:
        return "Нет подтверждения доставки"
    try:
        rating = float(str(r.get("rating")).replace(",","."))
    except ValueError:
        return "Нет рейтинга продавца"
    if not 4.7 <= rating <= 5:
        return "Рейтинг вне диапазона 4,7–5"


def classify(r,decision,now):
    from avito_catalog_promising import classify as promising
    from avito_catalog_reread import reason as reread
    facts=r.get("offer_facts") or {}
    kind=(r.get("offer_type") or {}).get("kind")
    condition=facts.get("condition")
    issue=seller_issue(r)
    lot,positions=r.get("catalog_lot"),r.get("catalog_multi")
    form="multi" if positions else "lot" if lot else "single" if facts.get("composition")=="product" else "unknown"
    notes=[REASONS[decision]]
    if facts.get("condition_evidence"):
        notes.append("Описание продавца · "+facts["condition_evidence"])
    if issue:
        notes.append(issue)
    if facts.get("delivery_restricted") and r.get("region")=="rf":
        notes.append("Условия доставки требуют согласования с продавцом")
    if facts.get("condition")=="unchecked":
        notes.append("Уточнить возможность проверки и причину сомнения в исправности")
    if facts.get("delivery_refused"):
        notes.append("Проверить условия самовывоза")
    if r.get("attribute_conflict"):
        notes.append("Сверить заголовок и характеристики · "+r["attribute_conflict"])
    if r.get("price_changed_at"):
        notes.append("Последнее изменение цены · "+r["price_changed_at"])
    if r.get("original_target") is not None:
        notes.append("Исходная группа · "+str(r["original_target"]))
    status=r.get("status")
    check=reread(r,now)
    if check:
        notes.append(check)
    non_goods={"wanted","service","accessory","box","system"}
    if status!="в выдаче":
        tier,why="archive","Статус наблюдения · "+str(status)
    elif check:
        tier,why="reread",check
    elif r["region"]=="rf" and facts.get("delivery_refused"):
        tier,why="excluded","Продавец исключает доставку или указывает самовывоз"
    elif condition in ("parts","broken") or facts.get("defect") or kind in ("parts","broken"):
        tier,why="excluded","Признаки неисправности или продажи на запчасти"
    elif kind in non_goods or facts.get("composition") in non_goods or r.get("category") in {"system","accessory"}:
        tier,why="excluded","Другая цель объявления, готовая система или аксессуар"
    elif positions:
        tier,why="multi",positions["reason"]
    elif lot:
        tier,why="lot",lot["reason"]
    elif issue or r.get("attribute_conflict") or r.get("risk_hint") or not avito_link(r.get("url")):
        tier,why="review",issue or ("Противоречие в характеристиках" if r.get("attribute_conflict") else "Сверить риски и источник")
    elif decision=="candidate":
        tier,why="strict","Модель, цена и заявление о работоспособности прошли проверку"
    else:
        hint=promising(r,decision)
        why=REASONS[decision]
        if decision in {"unmatched","unsupported","lot_or_intent","condition_unconfirmed"}:
            if kind=="multi" or facts.get("composition")=="multi":
                why="Разобрать ассортимент и цены по позициям"
            elif r.get("kit_hint") or facts.get("contains_bundle") or kind=="bundle":
                why="Уточнить состав и цену возможного комплекта"
            elif (facts.get("quantity") or 0)>1:
                why="Уточнить количество и цену за единицу"
            elif condition=="unchecked":
                why="Уточнить работоспособность и возможность проверки"
            elif not r.get("matched"):
                why=UNRESOLVED
        tier,why=("promising",hint) if hint else ("review",why)
    review=r.get("model_review") if why in (UNRESOLVED,"Противоречие в характеристиках") else None
    if review:
        review=dict(review,from_unresolved=why==UNRESOLVED)
        why=review["reason"]
        notes.extend(review["evidence"])
    fields={k:r.get(k) for k in ("id","title","target","query","category","last_seen","detail_at",
                                 "rating","region","delivery","status","pending","model_basis","matched","attribute_conflict")}
    url=r.get("url")
    return dict(fields,card_price_conflict=bool(r.get("card_price_conflict")),model_review=review,adaptive=plan(r,tier,now),tier=tier,reason=why,decision=decision,form=form,price=r.get("last_price"),
                condition=condition,lot=lot,multi=positions,notes=notes,
                delivery_restricted=bool(facts.get("delivery_restricted") and r["region"]=="rf"),
                url=url if avito_link(url) else None,review_only=True)


def build(records,prices):
    decisions={}
    for group in prices["groups"]:
        for s in group["sources"]:
            if s["id"] in decisions:
                raise ValueError("Duplicate price ID")
            decisions[s["id"]]=s["decision"]
    now=datetime.fromisoformat(prices["at"])
    rows=[]
    for r in records:
        decision=decisions.pop(r["id"],None)
        if not decision:
            raise ValueError("Missing or duplicate catalog ID")
        rows.append(classify(r,decision,now))
    if decisions:
        raise ValueError("Incomplete catalog")
    due=[r for r in rows if r["adaptive"]["due"]]
    if any(r["tier"]=="archive" for r in due):
        raise ValueError("Archived listing in adaptive queue")
    schedule=dict(due=len(due),by_priority=Counter(r["adaptive"]["priority"] for r in due),
                  by_tier=Counter(r["tier"] for r in due))
    return dict(adaptive=schedule,at=prices["at"],review_only=True,labels=LABELS,counts=Counter(r["tier"] for r in rows),
                forms=Counter(r["form"] for r in rows),rows=rows)


def publish(records,prices,write):
    report=build(records,prices)
    data=json.dumps(report,ensure_ascii=False,separators=(",",":"))
    template=Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    write("catalog.json",data)
    write("catalog.html",template.replace("__DATA__",data.replace("<","\\u003c")))
    return report
