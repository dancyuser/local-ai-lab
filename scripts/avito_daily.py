"""Build two local daily ZIPs. No network or automatic promotion to the ledger."""
from collections import Counter, defaultdict
from contextlib import closing
from html import escape
from datetime import date, datetime, timedelta, timezone
import argparse
import json
import os
import re
import sqlite3
from zipfile import ZipFile, ZIP_DEFLATED

import avito_hourly as a
import avito_kits as kits
from avito_quality import catalogue, models, normalize
from market_watch import validate

MSK = timezone(timedelta(hours=3))


def day_of(stamp):
    return datetime.fromisoformat(stamp).astimezone(MSK).date()


def clean(value):
    text = re.sub(r"(?i)https?://\S+|[\w.+-]*@[\w.-]+|\b(?:t\.me|wa\.me)/\S+", "[контакт]",value or "")
    return re.sub(r"(?<!\d)(?:\+?7|8)(?:[\s().-]*\d){10}(?!\d)", "[телефон]",text)


def unknown_model(title):
    s = normalize(title)
    return bool(re.search(r"^процессоры (?:amd epyc|intel xeon e5[- ]?26\*)|"
                          r"^материнская плата [хx]99(?: lga\s*2011 ddr4)?$|"
                          r"процессор epyc [^,]+, [^,]+,|^серверн\w* память ddr4 (?:16|32)\s*(?:gb|гб) ecc(?: reg)?$",s))


def render_questions(day, rows):
    out = [f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <meta name=viewport content="width=device-width,initial-scale=1"><title>Вопросы за {day}</title>
    <style>body{{font:16px/1.5 system-ui;margin:4%;color:#143045;background:#f1f6f7}}
    details{{padding:14px;background:white;border-bottom:1px solid #d2dddd}}summary{{cursor:pointer}}
    a{{color:#006769}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
    <a href="index.html">Суточные архивы</a><h1>Вопросы за {day}</h1>
    <p>Последний пример для каждой пары объявления и причины. Полная история есть в questions.jsonl.</p>"""]
    last = {(x["id"],x["reason"]):x for x in rows}
    for x in sorted(last.values(),key=lambda r:(r["reason"],r["title"])):
        a.canonical(x["url"])
        out.append(f"""<details><summary><b>{escape(x['reason'])}</b> · {escape(x['title'])} · {x['price']} ₽</summary>
        <a href="{escape(x['url'])}" rel="noreferrer">Объявление {escape(x['id'])}</a>
        · {escape(x['target'])} · цикл {x['run']}<pre>{escape(x['attributes'])}

{escape(x['description'] or 'Полный текст пока не получен')}</pre></details>""")
    return "".join(out)+"</html>"


def package(path, files, meta):
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    with ZipFile(tmp,"w",ZIP_DEFLATED) as z:
        for name,rows in files.items():
            z.writestr(name+".jsonl","".join(a.dump(r)+"\n" for r in rows))
        z.writestr("manifest.json", json.dumps(dict(meta, counts={k:len(v) for k,v in files.items()}),
                                               ensure_ascii=False,indent=2))
    with ZipFile(tmp) as z:
        if z.testzip():
            raise ValueError("ZIP integrity check failed")
    tmp.replace(path)


def build(db, day, scans, root, provisional):
    policy = a.policy()
    batch = {}
    public = {k:[] for k in ("coverage","observations","offers","lots","positions","market")}
    private = {k:[] for k in ("questions","pending","excluded","errors")}
    reasons = Counter()
    seen_positions = set()

    def question(x,reason,group):
        detail = x.get("detail",x)
        category = ("pending" if reason in ("нужно описание","нужно обновить описание") else
                    "excluded" if reason in ("готовая система или сервер","пустая упаковка",
                       "указана неисправность","упаковка, запчасти или услуга","другой тип памяти",
                       "аксессуар или внешнее устройство","упаковка, дефект или запчасти") else "questions")
        if category=="questions":
            reasons[reason]+=1
        private[category].append(dict(run=run,id=x["id"],target=group,reason=reason,
            observed_at=x["at"],detail_at=x.get("detail_at"),price=x["price"],
            title=clean(x["title"]),description=clean(detail.get("description")),
            attributes=clean(detail.get("attributes")),url=x["url"]))

    for scan in scans:
        run = scan["run"]
        log = json.loads(scan["coverage"] or "{}")
        plan = db.execute("SELECT config FROM plans WHERE run=?",(run,)).fetchone()
        keys = [g["id"] for g in json.loads(plan[0])["groups"]] if plan else [
            k for k,v in log.items() if not k.startswith("_") and isinstance(v,dict)]
        items = list(a.snapshot(db,run))
        counts = Counter(x["target"] for x in items)
        for key in keys:
            stat = log.get(key,{})
            public["coverage"].append(dict(run=run,target=key,pages=stat.get("pages",0),
                raw=stat.get("cards"),saved=counts[key],unconfirmed=stat.get("unverified",[]),
                error=bool(stat.get("error")),broken=stat.get("broken",0)))
            if stat.get("error") or stat.get("broken"):
                private["errors"].append(dict(run=run,target=key,error=clean(stat.get("error")),broken=stat.get("broken")))
        for lid,msg in log.get("_details",{}).get("errors",{}).items():
            error=dict(run=run,id=lid,error=clean(msg))
            private["errors"].append(error)
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='inbox'").fetchone():
                continue
            row=db.execute("SELECT raw,at,source FROM inbox WHERE id=?",(lid,)).fetchone()
            if not row:
                continue
            try:
                card=a.card(json.loads(row["raw"]),{"city_slug":None})
            except ValueError:
                continue
            if not card or card["id"]!=lid:
                continue
            error.update(title=clean(card["title"]),url=card["url"],listing_seen_at=row["at"])
            if msg=="missing description and specifications":
                question(dict(card,at=row["at"]),"не получены описание и характеристики",row["source"] or "other")
        if log.get("error"):
            private["errors"].append(dict(run=run,error=clean(log["error"])))
        for x in items:
            base = dict(run=run,id=x["id"],target=x["target"],observed_at=x["at"])
            offers = [o for o in x["offers"] if o["memory_verified"] and 0<o["price"]<=150000]
            if x.get("price") and x["price"]<=150000:
                public["observations"].append(dict(base,cover_rub=x["price"],condition=x["condition"],
                    reviews=x.get("reviews"),rating=x.get("rating"),quantity_hint=x.get("quantity_hint"),
                    review_grade=x["review_grade"],city=x["city"],delivery=x.get("delivery"),seller_issue=x["seller_issue"],
                    detail_at=x.get("detail_at"),priced=bool(offers)))
            if x.get("level") in ("цена объявления","проверено по тексту"):
                public["market"].append(dict(base,level=x["level"],cover_rub=x["price"],city=x["city"],
                    delivery=x.get("delivery"),rating=x.get("rating"),reviews=x.get("reviews"),grade=x["review_grade"]))
            for offer in offers:
                public["offers"].append(dict(base,price_rub=offer["price"],source=offer["source"],
                                              detail_at=x["detail_at"]))
            if x.get("stream") and x["seller_issue"] and not x.get("detail_at"):
                question(x,"нужно описание",x["target"])
            elif not offers or len(offers)!=len(x["offers"]):
                question(x,x["reason"] if not x["offers"] else "не подтверждена память",x["target"])
            positions = [] if x.get("stream") and x["seller_issue"] else catalogue(x)
            if offers and any(p.get("terms") for p in positions):
                question(x,"особые условия цены",x["target"])
            if offers and len(models(normalize(x["title"])))>max(1,len(positions)):
                question(x,"часть позиций требует разбора",x["target"])
            for pos in positions:
                key = run,x["id"],pos["model"],pos["price"]
                if key in seen_positions or not 0<pos["price"]<=150000:
                    continue
                seen_positions.add(key)
                public["positions"].append(dict(run=run,id=x["id"],model=pos["model"],
                    price_rub=pos["price"],review=pos["review"],terms=pos.get("terms"),observed_at=pos["observed"]))
            if len(offers)==1 and len(x["offers"])==1:
                row = a.staging_row(x,policy)
                if row:
                    batch[x["id"]] = row
        if plan and json.loads(plan[0]).get("stream"):
            for row in db.execute("SELECT i.data,d.at,d.data FROM inspections i JOIN details d USING(run,id) WHERE i.run=?",(run,)):
                value = json.loads(row[0])
                if not value.get("target"):
                    question(dict(value,detail=json.loads(row[2]),at=row[1],detail_at=row[1]),"нет совпадения с целями","other")
        for x in kits.snapshot(db,run):
            public["lots"].append(dict(run=run,id=x["id"],family=x["family"],sources=x["sources"],city=x.get("city"),
                rating=x.get("rating"),reviews=x.get("reviews"),grade=x.get("review_grade"),delivery=x.get("delivery"),
                observed_at=x["at"],cover_rub=x["price"],whole=x["whole"],detail_at=x["detail_at"]))
            if not x["whole"]:
                question(x,x["reason"],"kit")
        if plan:
            stream=json.loads(plan[0]).get("stream")
            matched = {x["id"] for x in items}
            matched.update(r[0] for r in db.execute("SELECT id FROM kits WHERE run=?",(run,)))
            for page in db.execute("SELECT * FROM pages WHERE run=?",(run,)):
                group = json.loads(page["config"])
                missing=set(json.loads(page["missing"]))
                for raw in json.loads(page["rows_json"]):
                    if stream:
                        from avito_flow import accepts
                        if not accepts(raw,page["page"]<0,missing):
                            continue
                    try:
                        item = a.card(raw,group)
                        if not item and unknown_model(raw.get("title") or ""):
                            other = a.card(raw,dict(group,title_pattern=None))
                            if other and other["id"] not in matched and 0<(other["price"] or 0)<=150000:
                                matched.add(other["id"])
                                question(dict(other,at=page["at"]),"в названии нет точной модели",page["target"])
                        if not item or item["price"] is not None:
                            continue
                        reason = "не разобрана цена"
                    except ValueError:
                        reason = "не разобран заголовок или URL"
                    private["errors"].append(dict(run=run,target=page["target"],reason=reason,
                        title=clean(raw.get("title")),price=clean(raw.get("price"))))
    public["market"] = list({(r["run"],r["id"]):r for r in public["market"]}.values())
    public["batch"] = [validate(x,policy) for x in batch.values()]
    meta = dict(schema=1,day=str(day),timezone="Europe/Moscow",basis="scan_start",provisional=provisional,
                generated_at=a.now(),runs=[dict(run=s["run"],started=s["started"],status=s["status"]) for s in scans])
    a.write(f"daily/{day}-questions.html",render_questions(day, private["questions"]))
    package(root/f"{day}-questions.zip",private,dict(meta,private=True,reasons=dict(reasons)))
    package(root/f"{day}-data.zip",public,dict(meta,private=False,staging_only=True))


def export(db, requested=None):
    root = a.HOME/"daily"
    root.mkdir(parents=True,exist_ok=True)
    kits.ensure(db)
    today = day_of(a.now())
    groups = defaultdict(list)
    for scan in db.execute("SELECT * FROM scans ORDER BY run"):
        groups[day_of(scan["started"])].append(scan)
    if requested:
        groups.setdefault(requested,[])
    else:
        groups.setdefault(today,[])
        groups.setdefault(today-timedelta(days=1),[])
    for day,scans in groups.items():
        if requested and day!=requested:
            continue
        paths = [root/f"{day}-{suffix}.zip" for suffix in ("data","questions")]
        if not requested and day<today and all(p.exists() for p in paths):
            with ZipFile(paths[0]) as z:
                if not json.loads(z.read("manifest.json"))["provisional"]:
                    continue
        active = any(s["status"] in ("running","manual","waiting") for s in scans)
        build(db,day,scans,root,day>=today or active)
    # Stage normalized public rows locally. Never publish or change the canonical ledger here.
    from avito_connector import build as prepare_inbox,coverage_csv
    from market_watch import DIR
    prepare_inbox(root,a.HOME/"incoming",DIR/"observations.jsonl")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='recoveries'").fetchone():
        (a.HOME/"incoming"/"coverage.csv").write_bytes(coverage_csv(db).encode("utf8"))
    links = []
    for path in sorted(root.glob("????-??-??-data.zip"),reverse=True):
        d = date.fromisoformat(path.name[:10])
        with ZipFile(path) as z:
            m = json.loads(z.read("manifest.json"))
        label = "обновляется" if m["provisional"] else "закрыт"
        review = f' · <a href="{d}-questions.html">Разобрать вопросы</a>' if (root/f"{d}-questions.html").exists() else ""
        links.append(f'<p>{d} · {label} · циклов {len(m["runs"])} · '
                     f'<a href="{d}-data.zip">Данные ZIP</a> · '
                     f'<a href="{d}-questions.zip">Вопросы ZIP (локально)</a>{review}</p>')
    a.write("daily/index.html",'''<!doctype html><meta charset=utf-8><title>Суточные архивы</title>
    <style>body{font:17px/1.6 system-ui;margin:5%;color:#143045}a{color:#006769}</style>
    <a href="../index.html">Сводка</a><h1>Суточные архивы</h1>
    По началу цикла, Москва. Для проверки в Market Watch используйте batch.jsonl из архива данных.
    Архив вопросов содержит тексты объявлений. Проверьте их перед передачей.'''+"".join(links))


def daily_snapshot(path, requested=None):
    """Keep ZIP generation and derived kit tables off the collector connection."""
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=30)) as source:
            source.backup(db,pages=128)
        db.row_factory = sqlite3.Row
        export(db,requested)


def run_daily(requested=None):
    path = a.HOME/"market.sqlite"
    daily_snapshot(path,requested)
    if requested is None:
        from avito_learning import scheduled
        from station_analysis import save
        try:
            scheduled()
        finally:
            # Publish the read-only assessment even when training fails.
            save(path)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day",type=date.fromisoformat)
    args = parser.parse_args()
    run_daily(args.day)
