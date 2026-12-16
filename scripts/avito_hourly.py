"""Hourly public listing sampler. All browser and market data stays private."""
import argparse
import json
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit, parse_qsl, urlencode

from avito_quality import assess, models, normalize, catalogue
from market_watch import canonical, policy, validate

HERE = Path(__file__).resolve().parent
HOME = HERE.parent / "private/avito"
DOM = (HERE / "avito_extension/avito_dom.js").read_text(encoding="utf8")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)


def trusted(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc not in ("www.avito.ru", "avito.ru"):
        raise ValueError("Only https://www.avito.ru URLs are accepted")
    return u


def search(cfg, group, page=1):
    u = trusted(group.get("url") or cfg["base"])
    args = {**cfg.get("filters", {}), **dict(parse_qsl(u.query)), **group.get("filters", {})}
    if group.get("query"):
        args["q"] = group["query"]
    args["s"] = "104"
    args.pop("p", None)
    if page > 1:
        args["p"] = page
    return u._replace(query=urlencode({k: v for k, v in args.items() if v is not None}), fragment="").geturl()


def metrics(row):
    author = (row.get("author") or "").splitlines()
    if author:
        row["author"] = author[0].strip()
        for part in author[1:]:
            if "отзыв" in part:
                row["reviews"] = part.strip()
    m = re.fullmatch(r"(\d[\s\d]*)\s*(?:отзыв(?:а|ов)?)?", row.get("reviews") or "", re.I)
    row["reviews"] = int("".join(m[1].split())) if m else None
    rating = (row.get("rating") or "").replace(",", ".")
    row["rating"] = float(rating) if re.fullmatch(r"[0-5](?:\.\d+)?", rating) and float(rating) <= 5 else None
    return row


def card(row, group, cfg=None):
    if not row.get("title") or not row.get("url"):
        raise ValueError("missing listing")
    url = trusted(row["url"])._replace(query="", fragment="").geturl().rstrip("/")
    lid = canonical(url)
    city = group.get("city_slug", (cfg or {}).get("city_slug"))
    if city and urlsplit(url).path.split("/")[1] != city:
        return None
    if group.get("title_pattern") and not re.search(group["title_pattern"], row["title"], re.I):
        return None
    mixed = len(models(normalize(row["title"]))) > 1
    if not mixed and any(term.casefold() in row["title"].casefold() for term in group.get("exclude", [])):
        return None
    price = re.fullmatch(r"(\d[\d\s]*)(?:[.,]00)?\s*(?:₽|руб\.?)?", row.get("price") or "")
    rub = int("".join(price[1].split())) if price else None
    return metrics(dict(row, id=lid, url=url, price=rub or None, mixed=mixed, pattern=group.get("title_pattern")))


def quantity(row):
    txt = "\n".join(row.get(k) or "" for k in ("description", "attributes", "title"))
    nums = set(re.findall(r"(?<![\d.,-])\b([1-9]\d{0,3})\s*(?:шт|штук[аи]?)\b", txt, re.I))
    return int(nums.pop()) if len(nums) == 1 else None


def database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS scans(
        run INTEGER PRIMARY KEY, started TEXT, status TEXT, coverage TEXT);
    CREATE TABLE IF NOT EXISTS seen(
        run INTEGER, target TEXT, id TEXT, at TEXT, price INTEGER, data TEXT,
        PRIMARY KEY(run,target,id));
    CREATE INDEX IF NOT EXISTS history ON seen(target,id,run);
    CREATE TABLE IF NOT EXISTS details(
        run INTEGER, id TEXT, at TEXT, data TEXT, PRIMARY KEY(id,run));
    CREATE VIEW IF NOT EXISTS series AS
        SELECT run,target,count(*) listings,count(price) priced,min(price) low,
        avg(price) mean,max(price) high FROM seen GROUP BY run,target;
    """)
    return db


class Blocked(Exception):
    pass


class Browser:
    def __init__(self, tab, delay):
        self.tab = tab
        self.delay = delay
        self.manual = False
        self.last = 0

    def read(self, url, detail=False):
        tab = self.tab
        trusted(url)
        time.sleep(max(0, self.last + self.delay - time.monotonic()))
        self.last = time.monotonic()
        res = tab.goto(url, wait_until="domcontentloaded", timeout=45000)
        tab.wait_for_timeout(4500)
        selector = '[data-marker="item-view/item-description"], [data-marker="item-view/description"]' if detail else '[data-marker="item"]'
        prompt = tab.get_by_text("Пройти проверку", exact=True).first
        if self.manual and not tab.locator(selector).count() and prompt.is_visible():
            tab.locator(selector).first.wait_for(timeout=900000)
            tab.wait_for_timeout(1500)
        loaded = tab.locator(selector).count() > 0
        trusted(tab.url)
        body = tab.locator("body").inner_text()[:500]
        if (not loaded and res.status in (401, 403, 429, 439)) or re.search(
                "доступ ограничен|проблема с ip|пройти проверку|подтвердите, что вы не робот",
                tab.title() + body, re.I):
            reason = "предложена проверка" if prompt.is_visible() else "доступ ограничен, кнопки проверки нет"
            raise Blocked(f"HTTP {res.status} / {reason}")
        if not loaded and res.status != 200:
            raise ValueError(f"HTTP {res.status}")
        if detail:
            final = trusted(tab.url)._replace(query="", fragment="").geturl().rstrip("/")
            if canonical(final) != canonical(url):
                raise ValueError("listing redirected")
        else:
            actual = dict(parse_qsl(urlsplit(tab.url).query))
            self.missing = [k for k,v in parse_qsl(urlsplit(url).query) if actual.get(k) != v]
            self.final_path = urlsplit(tab.url).path
        data = tab.evaluate("(" + DOM + ")", detail)
        if detail:
            if not (data.get("description") or data.get("attributes")):
                raise ValueError("missing description and specifications")
            return metrics(data)
        if not data and not re.search("ничего не найдено|не нашли ни одного объявления", body, re.I):
            raise ValueError("unknown search layout")
        return data


def collect(db, run, cfg, browser, log):
    queue = {}
    for group in cfg["groups"]:
        if not group.get("enabled", True):
            continue
        key = group["id"]
        stat = log[key] = dict(pages=0, cards=0, rejected=0, broken=0)
        for page in range(1, group.get("pages", cfg["pages"]) + 1):
            url = search(cfg, group, page)
            stat["url"] = url
            try:
                rows = browser.read(url)
            except ValueError as exc:
                stat["error"] = str(exc)
                break
            stat["pages"] += 1
            stat["cards"] += len(rows)
            filters = dict(parse_qsl(urlsplit(url).query))
            missing = set(getattr(browser, "missing", []))
            if missing:
                stat["missing_url_params"] = sorted(missing)
                stat["final_path"] = browser.final_path
                if missing & {"pmin", "pmax"}:
                    stat["price_check"] = "local"
                if missing - {"pmin", "pmax"}:
                    stat["unverified"] = sorted(missing - {"pmin", "pmax"})
                if missing - {"pmin", "pmax", "s", "q"} or ("q" in missing and not group.get("title_pattern")):
                    stat["error"] = "unconfirmed search filters"
                    break
            with db:
                for raw in rows:
                    try:
                        item = card(raw, group, cfg)
                    except ValueError:
                        stat["broken"] += 1
                        continue
                    if not item or not price_matches(item["price"], filters):
                        stat["rejected"] += 1
                        continue
                    item["bounds"] = {k:v for k,v in filters.items() if k in ("pmin","pmax")}
                    lid = item["id"]
                    db.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?,?,?,?)",
                               (run, key, lid, now(), item["price"], dump(item)))
                    queue[lid] = item
            if not rows:
                break
    log["_details"] = info = dict(attempted=0, saved=0, errors={})
    backlog = db.execute("""
        SELECT s.id, max(d.at) last_detail, min(first_seen) first_seen FROM
          (SELECT id, min(run) first_seen FROM seen GROUP BY id HAVING max(run)=?) s
        LEFT JOIN details d ON s.id=d.id GROUP BY s.id
        ORDER BY last_detail, first_seen, s.id""", (run,))
    def priority(row):
        lid, last, first = row
        x = queue[lid]
        mixed = len(set(re.findall(r"(?<!\d)[2345]0[56789]0(?!\d)", x["title"]))) > 1
        return (last is not None, not mixed if not last else False, last or "", first,
                x["price"] or 10**10)
    groups = {row["id"]:row["target"] for row in db.execute("SELECT id,target FROM seen WHERE run=?", (run,))}
    by_group = {}
    for row in sorted(backlog.fetchall(), key=priority):
        by_group.setdefault(groups[row[0]], []).append(row)
    ranked = sorted(((i, row) for group in by_group.values() for i, row in enumerate(group)),
                    key=lambda pair: (pair[1][1] is not None, pair[0], priority(pair[1])))
    for _, (lid, _, _) in ranked[:cfg["details"]]:
        info["attempted"] += 1
        try:
            data = browser.read(queue[lid]["url"], True)
        except ValueError as exc:
            info["errors"][lid] = str(exc)
            continue
        with db:
            db.execute("INSERT INTO details VALUES(?,?,?,?)", (run, lid, now(), dump(data)))
        info["saved"] += 1
    info["unique"] = len(queue)
    return "partial" if info["errors"] or any(
        v.get("error") or v.get("broken") or v.get("unverified") for v in log.values()) else "ok"


def price_matches(price, filters):
    if not {"pmin", "pmax"}.intersection(filters):
        return True
    return (price is not None and price >= int(filters.get("pmin", 0))
            and ("pmax" not in filters or price <= int(filters["pmax"])))


def snapshot(db, run):
    defaults = json.loads((HERE.parent/"marketplace/watch/avito.example.json").read_text(encoding="utf8"))
    patterns = {g["id"]:g.get("title_pattern") for g in defaults["groups"]}
    for r in db.execute("""
        SELECT s.*, d.at detail_at,d.data detail,
        (SELECT data FROM seen old WHERE old.run=d.run AND old.id=s.id LIMIT 1) original,
        (SELECT price FROM seen x WHERE x.target=s.target AND x.id=s.id AND x.run<s.run
         ORDER BY x.run DESC LIMIT 1) previous,
        (SELECT min(at) FROM seen x WHERE x.target=s.target AND x.id=s.id) first_at
        FROM seen s LEFT JOIN details d ON d.id=s.id AND d.run=(
          SELECT max(run) FROM details WHERE id=s.id AND run<=s.run)
        WHERE s.run=? ORDER BY target,price""", (run,)):
        item = json.loads(r["data"])
        detail = json.loads(r["detail"] or "{}")
        for key, value in detail.items():
            if value is not None and (r["detail_at"] >= r["at"] or item.get(key) is None):
                item[key] = value
        orig = json.loads(r["original"] or "{}")
        stale = bool(detail and (orig.get("title") != item["title"] or orig.get("price") != item["price"]
                     or (datetime.fromisoformat(r["at"]) - datetime.fromisoformat(r["detail_at"])).total_seconds()>86400))
        item.update(stale=stale, target=r["target"], at=r["at"], first_at=r["first_at"],
                   previous=r["previous"], detail_at=r["detail_at"], quantity_hint=quantity(item))
        item.setdefault("pattern", patterns.get(item["target"]))
        item.setdefault("bounds", {"pmax":150000})
        item.update(assess(item))
        if item["offers"]:
            item["offers"] = [o for o in item["offers"] if price_matches(o["price"], item.get("bounds", {}))]
            for o in item["offers"]:
                o["above_start_budget"] = o["price"] > 100000
            if not item["offers"]:
                item["reason"] = "вне диапазона цен"
        yield item


def write(name, content):
    temp = HOME / (name + ".tmp")
    temp.write_text(content, encoding="utf8")
    temp.replace(HOME / name)


def report(db):
    scans = db.execute("SELECT * FROM scans ORDER BY run DESC LIMIT 168").fetchall()
    run = db.execute("SELECT max(run) FROM seen").fetchone()[0]
    items = list(snapshot(db, run))
    positions = {}
    for item in items:
        for pos in catalogue(item):
            if price_matches(pos["price"], item["bounds"]):
                positions[(pos["id"],pos["model"],pos["price"])] = pos
    def e(x):
        return escape(str(x if x is not None else "—"))
    html = ["""<!doctype html><meta charset=utf-8><title>Авито · Local AI Lab</title>
    <style>body{font:16px system-ui;background:#f2f5f7;color:#123144;margin:4%}
    table{border-collapse:collapse;background:white;width:100%}td,th{padding:10px;
    border-bottom:1px solid #ddd;text-align:left;vertical-align:top}a{color:#006769}
    summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:75vw}
    b{color:#ac421c}p{line-height:1.6}</style><h1>Авито · Local AI Lab</h1>"""]
    html.append('<a href="archive.html">Все сохранённые объявления и поиск по архиву</a>')
    if scans:
        s = scans[0]
        html.append(f'<p>Последний запуск {e(s["started"])} · <b>{e(s["status"])}</b></p>'
                    f'<details><summary>Охват и ошибки</summary><pre>{e(s["coverage"])}</pre></details>')
    html.append(f'<h2>Срез с объявлениями № {e(run)} · уникальных ID {len(set(x["id"] for x in items))}</h2>'
                '<p>Цены предложения в ₽. Медианы по поиску включают разные комплектации. '
                'Количество — подсказка из текста. Время UTC. Прочерк означает отсутствие данных.</p>')
    html.append('<h2>Позиции по тексту объявления</h2><p>Проверка текста не подтверждает наличие и исправность. '
                'У нескольких товаров учитывается только цена из строки описания. Знак ? означает, что объём памяти нужно уточнить.</p>'
                '<table><tr><th>Группа<th>Состояние<th>Цена, ₽<th>Источник<th>Основание</tr>')
    for x in items:
        for o in x["offers"]:
            html.append(f"""<tr><td>{e(x['target'])}{'' if o['memory_verified'] else ' ?'}<td>{e(x['condition'])}
                <td>{o['price']}{' · выше стартового бюджета' if o['above_start_budget'] else ''}<td><a href="{e(x['url'])}">{e(o['source'])}</a><td>{e(o['evidence'])}""")
    html.append("</table>")
    if positions:
        html.append('<h2>Прайсы внутри объявлений</h2><p>Включая дополнительные модели. '
                    'Строки с ценой услуги пропускаются. Цены из прайсов не дублируются в групповых медианах.</p>'
                    '<table><tr><th>Модель<th>Цена, ₽<th>Строка продавца<th>Проверка')
        for p in positions.values():
            html.append(f"""<tr><td><a href="{e(p['url'])}">{e(p['model'])}</a><td>{p['price']}
                        <td>{e(p['evidence'])}<td>{'условия оплаты' if p['review'] else 'по тексту'}""")
        html.append("</table>")
    html.append('<h2>Все карточки выдачи</h2>')
    html.append('<table><tr><th>Группа / дата<th>Товар и описание<th>Цена / прошлая<th>Продавец<th>Рейтинг / отзывы<th>Шт.')
    for x in items:
        mark = " · впервые" if x["first_at"] == x["at"] else ""
        if x["offers"] and x["offers"][0]["source"]=="карточка" and x["previous"] and x["price"] and x["price"] <= .9*x["previous"]:
            mark += " · снижение ≥10%"
        html.append(f"""<tr><td>{e(x['target'])}<br>{e(x['at'])}<br>{e(x.get('published'))}
        <td><a href="{e(x['url'])}" rel="noreferrer">{e(x['title'])}</a><b>{mark}</b><br>{e(x["reason"])}
        <details><summary>Подробнее · {e(x['detail_at'])}</summary>
        <pre>{e(x.get('attributes'))}

{e(x.get('description') or x.get('excerpt'))}</pre></details>
        <td>{e(x['price'])} / {e(x['previous'])}<td>{e(x.get('author'))}
        <td>{e(x.get('rating'))} / {e(x.get('reviews'))}<td>{e(x['quantity_hint'])}""")
    html.append('</table><h2>История цен после проверки текста · последние 168 запусков</h2>'
                '<table><tr><th>UTC<th>Статус<th>Лимит поиска<th>Группа<th>Карточек всего<th>Позиций<th>Мин.<th>Медиана<th>Макс.')
    series = []
    for scan in scans:
        limits = set(re.findall(r"pmax=(\d+)", scan["coverage"] or ""))
        cap = int(limits.pop()) if len(limits)==1 else None
        seen = items if scan["run"]==run else list(snapshot(db, scan["run"]))
        for row in db.execute("SELECT * FROM series WHERE run=?", (scan["run"],)):
            prices = [o["price"] for x in seen if x["target"] == row["target"] for o in x["offers"] if o["memory_verified"]]
            summary = dict(row, started=scan["started"], status=scan["status"], search_cap=cap, priced=len(prices),
                           low=min(prices,default=None), high=max(prices,default=None),
                           mean=sum(prices)/len(prices) if prices else None,
                           median=median(prices) if prices else None)
            series.append(summary)
            html.append("<tr>" + "".join("<td>"+e(summary[k]) for k in
                        "started status search_cap target listings priced low median high".split()))
    write("index.html", "".join(html)+"</table>")
    archive(db)
    write("latest.json", dump(dict(run=run, items=items, series=series, catalogue=list(positions.values()),
                                   scans=[dict(s) for s in scans])))


def archive(db):
    """Search locally, retaining last known facts even if the marketplace is unavailable."""
    rows = []
    history = db.execute("""
        SELECT s.id,s.target,s.at,s.data,s.price,scans.status,
          (SELECT data FROM details d WHERE d.id=s.id ORDER BY run DESC LIMIT 1) detail,
          (SELECT at FROM details d WHERE d.id=s.id ORDER BY run DESC LIMIT 1) detail_at
        FROM seen s JOIN scans USING(run)
        WHERE s.run=(SELECT max(x.run) FROM seen x WHERE x.id=s.id AND x.target=s.target)
        ORDER BY s.at DESC, s.price""")
    for row in history:
        item = json.loads(row["data"])
        detail = json.loads(row["detail"] or "{}")
        values = [row["target"], item["title"], row["price"], row["at"], row["status"],
                  item.get("author") or detail.get("author"), item.get("reviews") if item.get("reviews") is not None else detail.get("reviews"),
                  detail.get("description") or item.get("excerpt"), detail.get("attributes"), row["detail_at"]]
        rows.append((values, item["url"]))
    root = HERE.parent
    hw = {h["id"]: h["name"] for h in json.loads((root/"hardware/registry.json").read_text(encoding="utf8"))}
    for entry in json.loads((root/"marketplace/registry.json").read_text(encoding="utf8")):
        if not entry["id"].startswith("AV-"):
            continue
        title = ", ".join(hw.get(h, h) for h in entry.get("hardware_ids", []))
        rows.append((["архив " + entry["id"], title, entry.get("price_rub"), entry.get("observed"),
                      entry.get("availability"), None, None, entry.get("notes"), None, None], None))
    html = ["""<!doctype html><meta charset=utf-8><title>Локальный архив · Авито</title>
    <style>body{font:16px system-ui;color:#173549;margin:3%}input,select{padding:10px;font:inherit}
    table{border-collapse:collapse;width:100%;margin:20px 0}td,th{text-align:left;vertical-align:top;
    padding:10px;border-bottom:1px solid #ddd;white-space:pre-line;overflow-wrap:anywhere}
    th{position:sticky;top:0;background:#e6f3f2}a{color:#006769}small{color:#456}</style>
    <a href="index.html">К отчёту</a><h1>Локальный архив</h1>
    <p>Последнее наблюдение по ID и группе. Архив AV — старые ценовые наблюдения проекта,
    включая варианты комплектаций. Наличие не подтверждено. Даты чекера в UTC.</p>
    <input id="q" type="search" placeholder="Поиск по словам">
    <input id="cap" type=number min=0 placeholder="До ₽">
    <select id="scope"><option value="">Все источники</option><option value="live">Чекер</option>
    <option value="archive">Реестр проекта</option></select> <output id="total"></output>
    <table><thead><tr><th>Группа<th>Товар<th>₽<th>Дата<th>Статус<th>Автор<th>Отзывы<th>Описание<th>Характеристики<th>Детали от</thead><tbody>"""]
    for values, url in rows:
        cells = [escape(str(v)) if v is not None else "—" for v in values]
        if url:
            canonical(url)
            cells[1] = f'<a rel="noreferrer" href="{escape(url)}">{cells[1]}</a>'
        kind = "live" if url else "archive"
        html.append(f'<tr data-kind="{kind}"><td>' + "</td><td>".join(cells) + "</td></tr>")
    html.append(r"""</tbody></table><script>
    const el=id=>document.getElementById(id)
    function show(){
      const words=el("q").value.toLowerCase().trim().split(/\s+/)
      const limit=el("cap").value, src=el("scope").value
      let n=0
      for(const row of document.querySelectorAll("tbody tr")){
        const text=row.textContent.toLowerCase()
        row.hidden=!(words.every(w=>text.includes(w)) && (!src || row.dataset.kind===src)
          && (!limit || Number(row.cells[2].textContent)<=Number(limit)))
        if(!row.hidden)n++
      }
      el("total").value="Показано "+n
    }
    document.addEventListener("input",show)
    show()</script>""")
    write("archive.html", "".join(html))


def stage(db):
    # Deliberately ambiguous until manually reviewed in Market Watch.
    p = policy()
    known = {t["id"] for t in p["targets"]}
    batch = {}
    run = db.execute("SELECT max(run) FROM scans WHERE status='ok'").fetchone()[0]
    for x in snapshot(db, run):
        if len(x["offers"])!=1 or not x["offers"][0]["memory_verified"]:
            continue
        if x["target"] not in known or x["id"] in batch:
            continue
        region = x["url"].split("/")[3]
        if region != "sankt-peterburg":
            continue
        flags = ["stock_unknown", "price_basis_unknown"]
        if x.get("reviews") is not None and x["reviews"] < 5:
            flags.append("few_reviews")
        row = dict(url=x["url"], observed_at=x["at"], target=x["target"],
                   sku_key="unverified-"+x["id"], region="spb", condition="unknown",
                   identity="ambiguous", availability="listed", price_rub=x["offers"][0]["price"],
                   price_basis="unknown", quantity=None, delivery_rub=None,
                   extras_rub=None, flags=flags)
        batch[x["id"]] = validate(row, p)
    write("batch.jsonl", "".join(dump(v)+"\n" for v in batch.values()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["scan", "interactive", "report", "native"])
    mode = parser.parse_args().mode
    HOME.mkdir(parents=True, exist_ok=True)
    path = HOME / "config.json"
    if not path.exists():
        shutil.copyfile(HERE.parent/"marketplace/watch/avito.example.json", path)
    db = database(HOME/"market.sqlite")
    if mode == "report":
        report(db)
        stage(db)
        return 0
    log = {}
    status = "failed"
    with db:
        run = db.execute("INSERT INTO scans(started,status) VALUES(?,'running')", (now(),)).lastrowid
    try:

        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
        active = [g for g in cfg["groups"] if g.get("enabled", True)]
        if not active or len(set(g["id"] for g in active)) != len(active):
            raise ValueError("Need unique enabled groups")
        if not 0 <= cfg["details"] <= 50 or any(not 1 <= g.get("pages", cfg["pages"]) <= 5 for g in active):
            raise ValueError("pages 1..5, details 0..50")
        if mode == "native":
            from avito_native import Extension
            log["_source"] = {"browser": "Chrome extension"}
            status = collect(db, run, cfg, Extension(cfg["delay"]), log)
        else:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                context = pw.chromium.launch_persistent_context(
                    str(HOME/"chrome"), channel="chrome", headless=mode=="scan")
                try:
                    reader = Browser(context.pages[0], max(8, cfg["delay"]))
                    reader.manual = mode == "interactive"
                    status = collect(db, run, cfg, reader, log)
                finally:
                    context.close()
    except Blocked as exc:
        status = "blocked"
        log["error"] = str(exc)
    except Exception as exc:
        log["error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
    finally:
        with db:
            db.execute("UPDATE scans SET status=?,coverage=? WHERE run=?", (status, dump(log), run))
        report(db)
        stage(db)
    if mode == "native":
        from avito_native import send
        send(dict(done=True, status=status, run=run))
    elif sys.stdout is not None:
        print(run, status, dump(log))
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
