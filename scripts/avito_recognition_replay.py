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
        summary["tiers"]=catalog.publish(rows.values(),result,write)["counts"]
    return result,summary,changes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    base=args.snapshot
    baseline=json.loads((base/"comparable-prices.json").read_text(encoding="utf8"))
    with closing(sqlite3.connect((base.parent/"market.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        details={(i,t):json.loads(j) for i,t,j in db.execute("SELECT id,at,data FROM details WHERE at<=?",(baseline["at"],))}
    files={}
    with (base/"preliminary.jsonl").open(encoding="utf8") as f:
        result,summary,changes=replay(map(json.loads,f),baseline,details,write=files.__setitem__)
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
