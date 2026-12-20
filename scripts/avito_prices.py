"""Private search-stage prices. Never feed these provisional rows to Market Watch."""
from collections import defaultdict, Counter
from datetime import datetime, timedelta
from html import escape
from statistics import median
import json

import avito_hourly as a


def histories(db):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    prices=defaultdict(list)
    if "offer_prices" in tables:
        for lid,at,price in db.execute("SELECT id,at,price FROM offer_prices ORDER BY at"):
            prices[lid].append((at,price))
    missed=dict(db.execute("SELECT id,min(misses) FROM presence GROUP BY id")) if "presence" in tables else {}
    unavailable={}
    if "read_failures" in tables:
        unavailable=dict(db.execute("""SELECT id,max(at) FROM read_failures
                 WHERE reason='listing unavailable' GROUP BY id"""))
    return prices,missed,unavailable


def annotate(history,row,raw,now):
    from avito_stream import offer_price
    prices,missed,unavailable=history
    lid=row["id"]
    path=prices.get(lid,[])
    price=offer_price(raw.get("price"))
    price=int(price) if price.isdecimal() and 0<int(price)<=150000 else None
    if price and (not path or path[-1][0]<row["at"] and path[-1][1]!=price):
        path=path+[(row["at"],price)]
    closed=lid in unavailable and unavailable[lid]>=max(row["detail_at"] or "",row["at"] or "")
    status=("недоступно" if closed else "пропуск" if missed.get(lid) else
            "устарело" if row["at"]<now else "в выдаче")
    return dict(status=status,missed_sweeps=missed.get(lid,0),first_price=path[0][1] if path else None,
                last_price=price,price_changes=sum(x[1]!=y[1] for x,y in zip(path,path[1:])),
                price_changed_at=path[-1][0] if len(path)>1 else None)


def summarize(records):
    result=[]
    for (target,region),rows in sorted(records.items()):
        prices=[r[0] for r in rows if r[0]]
        result.append(dict(target=target,region=region,seen=len(rows),pending=sum(r[1] for r in rows),
                       priced=len(prices),low=min(prices,default=None),median=median(prices) if prices else None,
                       high=max(prices,default=None)))
    return result


def build(db):
    history=histories(db)
    groups=defaultdict(list)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='crawl'").fetchone():
        for target,rf in db.execute("SELECT target,rf FROM crawl"):
            groups[target,"rf" if rf else "spb"]=[]
    now=a.now()
    cutoff=(datetime.fromisoformat(now)-timedelta(hours=24)).isoformat()
    summary=Counter()
    def add(row,raw,risk,kit,amounts,pending,cat):
        fields=annotate(history,row,raw,cutoff)
        summary[fields["status"]]+=1
        if fields["status"]=="в выдаче":
            key=row["target"] if row["matched"] else row["source"]
            eligible=(row["matched"] and not risk and cat not in ("accessory","system")
                      and (not kit or cat=="bundle") and len(amounts)<2)
            groups[key,row["origin"]].append((fields["last_price"] if eligible else None,pending))
        return fields
    def save(comparison=()):
        from avito_price_audit import compare, render
        report=compare(comparison,now)
        a.write("comparable-prices.json",a.dump(report))
        a.write("comparable-prices.html",render(report))
        rows=summarize(groups)
        a.write("search-prices.json",a.dump(dict(at=now,status=dict(summary),groups=rows)))
        body=[]
        for r in rows:
            values=[r["target"],"СПб" if r["region"]=="spb" else "РФ с доставкой",
                    r["seen"],r["pending"],r["priced"],r["low"],r["median"],r["high"]]
            body.append("<tr>"+"".join("<td>"+escape(str(x if x is not None else "—")) for x in values))
        a.write("search-prices.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
        <title>Цены в выдаче Авито</title><style>body{{font:16px/1.55 system-ui;color:#152f46;margin:4%}}
        table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:8px}}
        th{{background:#134455;color:white;position:sticky;top:0}}tr:nth-child(even){{background:#eef5f7}}</style>
        <h1>Цены в выдаче за 24 часа</h1><p>{now} UTC · видели {summary['в выдаче']} ·
        старше суток {summary['устарело']} · не встретились при полном обходе {summary['пропуск']} ·
        недоступны {summary['недоступно']}</p>
        <p>Каждый ID учтён один раз. Объявления без совпадения отнесены к последнему запросу и исключены
        из расчёта цен. Отсеяны явные подмены и неоднозначные предложения с несколькими ценами.
        Суммы в рублях за объявление, модели и комплектации могут различаться.
        Описание и состав ещё требуют проверки. Эти цены не публикуются в Market Watch.</p>
        <a href="comparable-prices.html">Сопоставимые предложения</a> · <a href="preliminary.html">Состав очереди</a> · <a href="sweep.html">Прохождение страниц</a>
        <table><tr><th>Запрос<th>Регион<th>ID<th>В очереди<th>С ценой для расчёта<th>Мин.<th>Медиана<th>Макс.
        {''.join(body)}</table></html>""")
        return report
    return add,save
