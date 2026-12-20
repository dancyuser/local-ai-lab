"""Re-run recognition at a frozen timestamp. Only read details with the original ID and time."""
from contextlib import closing
from collections import Counter
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
import argparse
import json
import sqlite3

import avito_catalog as catalog
import avito_orientation as orientation
from avito_model_review import audit, unresolved
from avito_evidence import enrich
from avito_facets import inspect_offer
from avito_price_audit import compare, render, REASONS, avito_link
from avito_target_resolution import resolve


def sources(report):
    return {s["id"]:dict(s,target=g["target"],region=g["region"])
            for g in report["groups"] for s in g["sources"]}


def replay(records, baseline, details, *, write=None):
    before = sources(baseline)
    cutoff = datetime.fromisoformat(baseline["at"])-timedelta(days=1)
    rows = {}
    metadata = {}
    fresh = set()
    for r in records:
        lid = r["id"]
        if lid in rows or lid not in before or any(before[lid][k]!=r[k] for k in ("title","last_price","detail_at","last_seen")):
            raise ValueError("Different snapshot or duplicate ID")
        detail = details.get((lid,r["detail_at"]))
        if r["detail_at"] and detail is None:
            raise ValueError("Missing original detail")
        if detail and not r["pending"]:
            if r["status"]=="в выдаче" and cutoff<=datetime.fromisoformat(r["detail_at"])<=datetime.fromisoformat(baseline["at"]):
                fresh.add(lid)
            body = detail.get("description") or ""
            if body and r.get("offer_type",{}).get("source")=="detail":
                r=dict(r,offer_facts=inspect_offer(r["title"],body))
            r=enrich(r,detail.get("attributes"),body)
        if write and detail and not r["pending"]:
            metadata[lid]=orientation.evidence(detail.get("description"),detail.get("attributes"),detail.get("author"))
        rows[lid]=catalog.prepare(resolve(r),(detail or {}).get("description"),(detail or {}).get("attributes"))
    if rows.keys()!=before.keys():
        raise ValueError("Incomplete replay")
    result=compare(rows.values(),baseline["at"])
    after=sources(result)
    def count(items):
        return Counter(x["decision"] for x in items)
    changes=[]
    for lid,s in after.items():
        old=before[lid]["decision"]
        if "candidate" in (old,s["decision"]):
            r=rows[lid]
            facts=r.get("offer_facts") or {}
            changes.append(dict(s,previous=old,model_basis=r.get("model_basis") or "title",
                                evidence=facts.get("condition_evidence")))
    summary=dict(at=baseline["at"],total=len(rows),fresh=len(fresh),
                 before=count(before.values()),after=count(after.values()),
                 fresh_before=count(before[k] for k in fresh),fresh_after=count(after[k] for k in fresh))
    if write:
        report=catalog.publish(rows.values(),result,write)
        summary["tiers"]=report["counts"]
        orientation.publish(rows.values(),report,metadata,write)
    return result,summary,changes


def price_audit(prior,current):
    """Follow the exact unresolved kit cohort. A changed classification is not a price."""
    result=[]
    for lid,old in prior.items():
        if old.get("tier")!="lot" or old["lot"].get("price_basis")!="unknown":
            continue
        row=current[lid]
        lot=row.get("lot") if row["tier"]=="lot" else None
        result.append(dict(id=lid,title=row["title"],url=row.get("url"),tier=row["tier"],
                           price=row["price"],total=lot.get("lot_price") if lot else None,
                           basis=lot["price_basis"] if lot else "reclassified",
                           issue=lot["price_issue"] if lot else "reclassified",
                           action=lot["price_action"] if lot else row["reason"],
                           variants=lot.get("variants",[]) if lot else []))
    return result


def render_kit_prices(delta):
    from avito_orientation import money
    names=dict(resolved="Цена всего комплекта",likely="Вероятно за весь набор",
               reclassified="Перенесены из комплектов",unit="За единицу",quantity="Количество",
               unspecified="Цена объявления без привязки",separate="Позиции продаются отдельно",
               conflict="Расхождение сумм",prepay="Предоплата",delivery="Оплата или доставка",
               composition="Состав",negotiable="Договорная цена",missing="Нет цены",options="Варианты")
    entries=delta["price_audit"]
    out=['<!doctype html><html lang=ru><meta charset=utf-8><title>Разбор цен комплектов</title>',
         '<style>body{font:16px/1.5 system-ui;margin:4%;color:#193753}table{border-collapse:collapse;width:100%}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}a{color:#00665d}small{display:block}td:first-child{width:40%}</style>',
         '<a href="catalog.html">Каталог</a> · <a href="orientation.html">Цены компонентов с архивом</a>',
         f'<h1>Разбор спорных цен · {len(entries)} ID</h1><p>{escape(delta["at"])}. '
         'Исходная группа фиксирована. Цена из заголовка карточки может относиться к одной позиции. '
         'Итог показан только при однозначной привязке суммы. Состояние требует отдельной проверки.</p>']
    for issue,label in names.items():
        matches=[x for x in entries if x["issue"]==issue]
        if not matches:
            continue
        out.append(f'<h2>{label} · {len(matches)}</h2><table><tr><th>Объявление<th>Цена, ₽<th>Итог, ₽<th>Что проверить')
        for x in sorted(matches,key=lambda x:x["price"] or 0):
            title=escape(x["title"])
            if avito_link(x["url"]):
                title=f'<a href="{escape(x["url"])}" rel="noreferrer">{title}</a>'
            out.append(f'<tr><td>{title}<small>{escape(x["id"])} · {catalog.LABELS[x["tier"]]}</small>'
                       f'<td>{money(x["price"])}<td>{money(x["total"])}<td>{escape(x["action"])}')
            for v in x["variants"]:
                out.append(f'<small>{escape(v["name"])} · {money(v["price"])} ₽</small>')
        out.append("</table>")
    return "".join(out)+"</html>"


def compare_catalogs(prior,current):
    """Compare recognition only, never mix snapshots or interpret scheduling as new reads."""
    def index(data):
        result={r["id"]:r for r in data["rows"]}
        if len(result)!=len(data["rows"]):
            raise ValueError("Duplicate catalog ID")
        return result
    a,b=index(prior),index(current)
    if a.keys()!=b.keys() or prior["at"]!=current["at"]:
        raise ValueError("Different catalog snapshots")
    def stats(items):
        lots=[r["lot"] for r in items if r["tier"]=="lot"]
        return dict(tiers=Counter(r["tier"] for r in items),
                    unresolved=sum(unresolved(r) for r in items),
                    basis=Counter(lot["price_basis"] for lot in lots),
                    lot_prices=sum(bool(lot.get("lot_price")) for lot in lots),
                    modeled_lots=sum(any(part.get("model") for part in lot.get("parts",())) for lot in lots),
                    variants=sum(bool(lot.get("variants")) for lot in lots))
    changes=[]
    for lid,x in a.items():
        y=b[lid]
        if any(x.get(k)!=y.get(k) for k in ("detail_at","last_seen","status","price","title","region","pending")):
            raise ValueError("Observations changed")
        if (x["tier"],x["target"],x["reason"])!=(y["tier"],y["target"],y["reason"]):
            changes.append(dict(id=lid,title=y["title"],before=x["tier"],after=y["tier"],
                                old_model=x["target"],new_model=y["target"],reason=y["reason"]))
    cohort=audit(a,b)
    kits=price_audit(a,b)
    return dict(at=current["at"],total=len(a),before=stats(a.values()),after=stats(b.values()),
                price_audit=kits,price_results=Counter(r["issue"] for r in kits),
                price_basis=Counter(r["basis"] for r in kits),
                model_tiers=Counter(r["tier"] for r in cohort),
                model_audit=cohort,model_results=Counter(r["result"] for r in cohort),
                retained_strict=sum(a[k]["tier"]==b[k]["tier"]=="strict" for k in a),
                plan=current["adaptive"],changes=changes)


def render_audit(delta):
    rows=delta["model_audit"]
    results={"conflict":"Противоречие","platform":"Другая платформа","capacity":"Объём",
             "order":"Под заказ","range":"Ассортимент","quantity":"Состав и количество",
             "gpu":"Другая видеокарта","board":"Маркировка платы","memory":"Параметры модуля",
             "unrelated":"Другое устройство","generation":"Поколение памяти","variant":"Вариант",
             "sample":"Образец","missing":"Нет маркировки","matched":"Группа определена",
             "pending":"Без заключения",**catalog.LABELS}
    html=['<!doctype html><html lang=ru><meta charset=utf-8><title>Разбор моделей</title>',
          '<style>body{font:16px/1.5 system-ui;margin:4%;color:#123451}table{border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}a{color:#075995}small{display:block}</style>',
          f'<a href="catalog.html">Все предложения</a><h1>Разбор моделей · {len(rows)}</h1>',
          f'<p>Исходная группа ручной проверки · {escape(delta["at"])}. Упоминание в описании может относиться к совместимости. Решение о покупке требует проверки.</p>']
    for code,n in sorted(delta["model_results"].items(),key=lambda item:-item[1]):
        html.append(f'<h2>{escape(results.get(code,code))} · {n}</h2><table><tr><th>Объявление<th>Запрос<th>Результат<th>Основания')
        for row in rows:
            if row["result"]!=code:
                continue
            name=escape(row["title"] or row["id"])
            if avito_link(row["url"]):
                name=f'<a href="{escape(row["url"])}">{name}</a>'
            note=escape(catalog.LABELS[row["tier"]])
            if code=="matched":
                note+=" · "+escape(row["target"])
            html.append(f'<tr><td>{name}<small>{escape(str(row["id"]))}</small><td>{escape(row["query"] or "—")}<td>{note}<td>'+
                        escape(row["reason"])+"".join("<small>"+escape(value)+"</small>" for value in row["evidence"]))
        html.append("</table>")
    return "".join(html)+"</html>"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--prior-catalog",type=Path,help="catalog.json from the same frozen observations")
    args=parser.parse_args()
    base=args.snapshot
    baseline=json.loads((base/"comparable-prices.json").read_text(encoding="utf8"))
    with closing(sqlite3.connect((base.parent/"market.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        details={(i,t):json.loads(j) for i,t,j in db.execute("SELECT id,at,data FROM details WHERE at<=?",(baseline["at"],))}
    files={}
    with (base/"preliminary.jsonl").open(encoding="utf8") as f:
        result,summary,changes=replay(map(json.loads,f),baseline,details,write=files.__setitem__)
    if args.prior_catalog:
        prior=json.loads(args.prior_catalog.read_text(encoding="utf-8-sig"))
        delta=compare_catalogs(prior,json.loads(files["catalog.json"]))
        files["model-audit.html"]=render_audit(delta)
        files["kit-prices.html"]=render_kit_prices(delta)
        files["catalog-delta.json"]=json.dumps(delta,ensure_ascii=False,indent=2)
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    for name,content in files.items():
        (out/name).write_text(content,encoding="utf8")
    for name,data in (("summary",summary),("changes",changes),("comparable-prices",result)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    (out/"comparable-prices.html").write_text(render(result),encoding="utf8")
    html=['<!doctype html><html lang=ru><meta charset=utf-8><title>Разбор отсева</title>',
          '<style>body{font:16px/1.5 system-ui;margin:4%;color:#123451}table{border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:left}a{color:#075995}</style>',
          '<h1>Проверка распознавания на одном снимке</h1>',
          f'<p>{escape(summary["at"])} · всего {summary["total"]} · в выдаче с прочитанной карточкой за сутки {summary["fresh"]}</p>',
          '<p>Цена объявления на дату снимка. Состояние со слов продавца. Наличие и доставку проверьте отдельно.</p>',
          '<a href="catalog.html">Каталог предложений</a> · <a href="comparable-prices.html">Все решения</a> · <a href="summary.json">Счётчики</a>',
          '<table><tr><th>Модель<th>Цена, ₽<th>Рейтинг<th>Ранее<th>Теперь<th>Объявление']
    if args.prior_catalog:
        html.insert(-1,'<p><a href="orientation.html">Ориентиры по ценам</a> · <a href="kit-prices.html">Спорные цены комплектов</a> · <a href="model-audit.html">Модели</a></p>')
    for s in sorted(changes,key=lambda x:(x["target"],x["last_price"])):
        link=escape(s["title"])
        if avito_link(s["url"]):
            link=f'<a href="{escape(s["url"])}">{link}</a>'
        html.append("<tr>"+"".join("<td>"+escape(str(v)) for v in
            (s["target"],s["last_price"],s["rating"],REASONS[s["previous"]],REASONS[s["decision"]]))+"<td>"+link)
    (out/"index.html").write_text("".join(html)+"</table></html>",encoding="utf8")
    print(summary)
    for s in changes:
        print(s["id"],s["previous"],s["target"],s["title"],s["last_price"],s["region"],s["rating"],s["delivery"])


if __name__=="__main__":
    main()
