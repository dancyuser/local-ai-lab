"""Publish aggregate reports alongside the existing Market Watch snapshot."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import unicodedata

from avito_dates import publication
import avito_daily as daily
import avito_hourly as a
import avito_connector as connector

ROOT = Path(__file__).resolve().parents[1]
REMOTE = "https://github.com/dancyuser/local-ai-lab.git"
BRANCH = "codex/avito-incoming-20261217"
PREFIX = "marketplace/watch/incoming/avito/2026-12-17/"
FIELDS = set("availability condition delivery_rub extras_rub flags identity observed_at price_basis price_rub quantity region sku_key target url".split())
CONTACT = re.compile(
    r"(?i)(?:\b(?:адрес\w*|улиц[аеыу]|проспект\w*|переул\w*|набережн\w*|шоссе|телефон\w*|телеграм\w*|ватсап\w*|whatsapp|telegram|самовывоз\w*|звоните|звонить|контакт\w*|тг|почта|метро|пункт выдачи|встреча|встретиться|забрать|подъезд\w*|зовут)\b"
    r"|\b(?:ул|д|корп|кв|пр-т|пер|оф|тел|м)\.\s*[\w\d]|@|https?:|www\.|(?:\w+\.)+(?:ru|рф|com|net|org|me|su|pro|io|рф)\b"
    r"|(?<!\d)(?:\+?\d[\s.()\-]*){9,}(?!\d)|\b[А-Яа-яЁё]{4,}\s+\d{1,3}[а-я]?,\s*(?:д|кв|подъезд|корп))")
RULES = {
    "упаковка": r"коробк|упаковк",
    "состояние": r"дефект|неисправ|не\s*работ|ремонт|запчаст|артефакт|разбор|под восстанов",
    "комплект": r"комплект|набор|в сборе|связк|сборк",
    "несколько товаров": r"в наличии \d|несколько|\d+\s*шт|за штуку|по отдельности",
}


def public_text(value):
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u2028","\n").replace("\u2029","\n")
    value = "".join(c for c in value if c in "\n\t" or unicodedata.category(c)[0] != "C")
    # Keep line-based masking for normal descriptions, but fail closed for
    # contacts split across lines or disguised with Unicode dash characters.
    value = "".join("-" if unicodedata.category(c) == "Pd" or c == "−" else c for c in value)
    parts = re.split(r"(\n)", value)
    def mask(s):
        folded=s.lower().translate(str.maketrans("acekopxtymhb","асекорхтумнв"))
        hit=CONTACT.search(s) or CONTACT.search(folded)
        if hit or re.search(r"(?i)\b(?:ул|пр|д|корп|кв|пр-т|пер|оф|тел|м)\.",s) or re.search(r"(?i)(?:\bпр\.|проезд|площадь|бульвар|проспект|\bдом\s*\d|\b(?:тг|tg|vk)\b|\b[а-я]{4,}(ская|ная|ский|ный)\s*,?\s*\d|\b\d{7,}\b)",folded):
            if hit and hit.start()>16:
                prefix=s[:hit.start()]
                end=max(prefix.rfind(". "),prefix.rfind("! "),prefix.rfind("? "))
                if end>10:
                    prefix=prefix[:end+1]
                elif hit.group().lower() not in ("самовывоз","встреча","звонить","звоните"):
                    prefix=""
                if prefix and not CONTACT.search(prefix) and not CONTACT.search(folded[:len(prefix)]) and not re.search(r"(?i)\b(?:ул|д|м|пр|пер|оф|тел|кв)\.|\d[\s-]*\d[\s-]*\d[\s-]*\d[\s-]*\d[\s-]*\d[\s-]*\d",prefix):
                    return prefix+" [контакты скрыты]"
            return "[контакты скрыты]"
        return s
    text = "".join(mask(s) for s in parts)
    # Scan the remaining text, so a masked phone on the next line cannot
    # absorb the preceding GPU number.
    if any("\n" in hit.group().rstrip() for hit in re.finditer(
            r"(?<!\d)(?:\+?\d[\s.()\-]*){9,}(?!\d)", text)):
        return "[контакты скрыты]"
    return daily.clean(text).strip()


def evidence(db, events):
    ids = sorted({a.canonical(e["url"]) for e in events})
    rows = []
    for lid in ids:
        row = db.execute("""SELECT d.at,d.data,i.raw FROM details d LEFT JOIN inbox i USING(id)
                            WHERE d.id=? ORDER BY d.at DESC LIMIT 1""", (lid,)).fetchone()
        detail = json.loads(row[1]) if row else {}
        raw = json.loads(row[2]) if row and row[2] else {}
        title = public_text(detail.get("currentTitle") or raw.get("title"))
        description = public_text(detail.get("description"))
        attributes = public_text(detail.get("attributes"))
        text = (title + "\n" + description).lower()
        hints = [key for key, pattern in RULES.items() if re.search(pattern, text)]
        if len(re.findall(r"\d[\d ]*\s*(?:₽|руб|р\.|тыс)", text)) >= 2:
            hints.append("несколько цен")
        if not description or description == "[контакты скрыты]":
            hints.append("нет описания")
        published=publication(detail.get("published"),row[0]) if row else {}
        if published:
            published["published_raw"]=detail["published"]
        rows.append(dict(id=lid, detail_at=row[0] if row else None, title=title, **published,
                         description=description, attributes=attributes, review_hints=hints))
    return rows


def prepare(db):
    folder = a.HOME/"incoming"
    receipt = json.loads((folder/"receipt.json").read_bytes())
    if receipt["review_only"] is not True or receipt["automatic_promotion"] is not False:
        raise ValueError("Not review only")
    files = {}
    for day, stats in receipt["days"].items():
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            raise ValueError("Invalid day")
        files[day+"-batch.jsonl"] = stats["sha256"]
    files["events.jsonl"] = receipt["events_sha256"]
    events = []
    for name, digest in list(files.items()):
        data = (folder/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Inconsistent export")
        for line in data.splitlines():
            item = json.loads(line)
            if set(item) != FIELDS:
                raise ValueError("Unexpected public fields")
            a.canonical(item["url"])
            if name == "events.jsonl":
                events.append(item)
        files[name] = data
    if not events or len(events) != receipt["new_events"]:
        raise ValueError("Missing events")
    texts = evidence(db, events)
    files["descriptions.jsonl"] = connector.encode(texts).encode()
    files["coverage.csv"] = connector.coverage_csv(db).encode()
    receipt["descriptions_sha256"] = hashlib.sha256(files["descriptions.jsonl"]).hexdigest()
    receipt["description_ids"] = len(texts)
    files["receipt.json"] = (json.dumps(receipt, indent=2)+"\n").encode()
    files["README.md"] = f"""# Авито · проверка Market Watch

Папка создана 17 декабря 2026 года. Она содержит обновляемый снимок.
В нём {len(events)} событий по {len(texts)} объявлениям. Последнее наблюдение — {max(e['observed_at'] for e in events)}.
Основной журнал остаётся без изменений. Данные за текущий день предварительные.

* events.jsonl содержит нормализованные события. Цена относится к объявлению, стоимость единицы требует проверки.
* descriptions.jsonl содержит последнее прочитанное описание, заголовок и характеристики по ID из events.jsonl. ID находится в конце ссылки после подчёркивания. Время чтения detail_at может отличаться от времени события. published_raw — отметка Авито, published_at — дата и время по Москве. При отсутствии года выбран последний прошедший календарный день с этой датой. Фрагменты с признаками контактов скрыты.
* review_hints отмечает слова для повторного контроля. Упоминание коробки может означать и продажу одной коробки, и наличие упаковки у исправной карты. Сверяйте описание, модель, состав лота и цену.
* Дневные файлы batch.jsonl служат входом для импортёра. Не складывайте их с событиями. В receipt.json находятся контрольные суммы и результат повторного импорта.
* coverage.csv отражает глубину поиска по регионам. Возврат на первую страницу не подтверждает завершение обхода.

Публичный снимок не содержит локального архива вопросов. Отсутствие карточки в выдаче не подтверждает продажу.
""".encode()
    return files, texts


def git(*args, data=None, env=None):
    # pythonw has no console. Explicitly detach every Git child from the desktop.
    options = {}
    if os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        options.update(creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=startup)
    child_env = dict(env if env is not None else os.environ,
                     GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never", GIT_PAGER="cat")
    return subprocess.run(["git", *args], cwd=ROOT, input=data,
                          stdin=subprocess.DEVNULL if data is None else None,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                          timeout=120, env=child_env, **options).stdout.strip()


HISTORY = "reports/avito-price-history.json"
STATION = "reports/avito-station.md"


def validate_station(markdown):
    text = unicodedata.normalize("NFKC", markdown)
    text = text.replace("https://github.com/dancyuser/local-ai-lab/", "")
    if not text.strip() or re.search(
            r"(?i)(?:@|://|//|www\.|avito\.ru|private[/\\]|[a-z]:\\|"
            r"\b(?:seller|listing|item)_?id\b|\d{9,}|(?:\+7|8)(?:[() .-]*\d){10}\b)", text):
        raise ValueError("Unsafe station report")


def prepare_reports(db):
    from avito_price_history import public_history, validate_history
    from avito_station import station_markdown
    history = public_history(db)
    validate_history(history)
    data = (json.dumps(history, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    markdown = station_markdown(db, history)
    validate_station(markdown)
    return {HISTORY: data, STATION: markdown.encode()}


def check_history(previous, current):
    totals = {row["day"]: row["observed_times"] for row in current["days"]}
    for row in previous["days"]:
        if totals.get(row["day"], 0) < row["observed_times"]:
            raise ValueError("Published observation history would shrink")


def publish(files, reports):
    if set(reports) != {HISTORY, STATION}:
        raise ValueError("Unexpected report paths")
    if git("remote","get-url","origin").decode()!=REMOTE or git("remote","get-url","--push","origin").decode()!=REMOTE:
        raise ValueError("Unexpected origin")
    ref = "refs/heads/"+BRANCH
    git("fetch","--no-tags","origin",ref+":refs/remotes/origin/"+BRANCH)
    base = git("rev-parse","refs/remotes/origin/"+BRANCH).decode()
    def ids(data):
        return {a.canonical(json.loads(line)["url"]) for line in data.splitlines()}
    if files and not ids(git("show",base+":"+PREFIX+"events.jsonl")) <= ids(files["events.jsonl"]):
        raise ValueError("Previously published ID missing, review manually")
    if git("ls-tree","--name-only",base,"--",HISTORY):
        check_history(json.loads(git("show",base+":"+HISTORY)), json.loads(reports[HISTORY]))
    with tempfile.TemporaryDirectory(dir=a.HOME) as tmp:
        env = dict(os.environ,GIT_INDEX_FILE=str(Path(tmp)/"index"),GIT_TERMINAL_PROMPT="0")
        git("read-tree",base,env=env)
        entries = []
        paths = {PREFIX+name: data for name, data in files.items()}
        paths.update(reports)
        for name, data in paths.items():
            oid = git("hash-object","-w","--stdin",data=data).decode()
            entries.append(f"100644 {oid}\t{name}\n")
        git("update-index","--index-info",data="".join(entries).encode(),env=env)
        tree = git("write-tree",env=env).decode()
        if tree != git("rev-parse",base+"^{tree}").decode():
            commit = git("commit-tree",tree,"-p",base,"-m","Refresh Avito market reports and price history").decode()
            git("push","origin",commit+":"+ref)
        else:
            commit = base
    if git("ls-remote","origin",ref).split()[0].decode()!=commit:
        raise ValueError("Remote verification failed")
    return commit


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--reports-only", action="store_true",
                        help="Skip all individual listings, descriptions and review exports")
    args=parser.parse_args()
    # Only hold the live reader during the incremental backup. ZIP creation,
    # validation and description preparation can take several seconds.
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True,timeout=30)) as source:
            source.backup(db,pages=256)
        db.row_factory=sqlite3.Row
        reports = prepare_reports(db)
        files, texts = {}, []
        if not args.reports_only:
            daily.export(db)
            files, texts=prepare(db)
            a.write("public-preview.jsonl",files["descriptions.jsonl"].decode())
    status=dict(at=datetime.now(timezone.utc).isoformat(),ids=len(texts),
                missing=sum("нет описания" in x["review_hints"] for x in texts),
                events=len(files.get("events.jsonl", b"").splitlines()),
                reports={name: hashlib.sha256(data).hexdigest() for name,data in reports.items()})
    if args.publish:
        status["commit"]=publish(files, reports)
        a.write("github-reports-status.json" if args.reports_only else "github-status.json",
                json.dumps(status,indent=2))
    print(status)


if __name__=="__main__":
    main()
