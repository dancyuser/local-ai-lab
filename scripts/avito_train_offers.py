"""Fit private offer-intent model and audit separately reviewed observations."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
from html import escape
from pathlib import Path
import json
import os
import re
import sqlite3
import sys

import avito_hourly as a
import avito_offer_types as ot


def samples(db):
    for lid,raw,data in db.execute("""SELECT i.id,i.raw,(SELECT data FROM details WHERE id=i.id
                                 ORDER BY run DESC LIMIT 1) FROM inbox i ORDER BY i.id"""):
        x=json.loads(raw)
        detail=json.loads(data or "{}")
        title=x.get("title") or ""
        body=detail.get("description") or x.get("excerpt") or ""
        # Display names are a weak proxy, deliberately conservative for a split.
        authors = tuple(sorted({sha256(" ".join(ot.normalize(x).split()).encode()).hexdigest()
                                for x in (x.get("author"), detail.get("author"))
                                if isinstance(x, str) and x.strip()}))
        yield dict(id=lid,title=title,body=body,full=bool(detail.get("description")),authors=authors,
                   group=" ".join(ot.normalize(title).split()),
                   text=ot.features(title,body))


def split_keys(r):
    """Group relistings even after punctuation edits, retitling or a new ID."""
    yield "id", r["id"]
    for author in r.get("authors", ()):
        yield "author", author
    for name in ("title", "body"):
        words = re.findall(r"\w+", ot.normalize(r[name]))
        if not words:
            continue
        if name == "title":
            words.sort()
        yield name, " ".join(words)
        if name == "body" and len(words) >= 24:
            yield "lead", " ".join(words[:16])
            yield "tail", " ".join(words[-16:])


def independent(rows, reserved):
    blocked = {key for r in reserved for key in split_keys(r)}
    for r in rows:
        if blocked.isdisjoint(split_keys(r)):
            yield r


def split(rows,review):
    reserved=[r for r in rows if r["id"] in review]
    examples={}
    conflicts=set()
    for r in independent(rows, reserved):
        if not r["group"]:
            continue
        k=ot.weak_label(r["title"],r["body"])
        if not k:
            continue
        key=r["group"]
        if key in examples and examples[key]["label"]!=k:
            conflicts.add(key)
        if key not in examples or r["full"]:
            examples[key]=dict(r,label=k)
    counts=Counter(v["label"] for k,v in examples.items() if k not in conflicts)
    train=[v for k,v in examples.items() if k not in conflicts and counts[v["label"]]>=3]
    return train,reserved


def fit(train):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    vector=TfidfVectorizer(analyzer="char_wb",ngram_range=(3,4),min_df=2,max_features=18000,lowercase=False)
    inputs=[r["text"] for r in train]
    matrix=vector.fit_transform(inputs)
    classifier=LogisticRegression(class_weight="balanced",max_iter=240,C=4)
    classifier.fit(matrix,[r["label"] for r in train],
                   sample_weight=[r.get("weight",1) for r in train])
    if len(classifier.classes_)<3:
        raise ValueError("Too few offer classes")
    model=dict(classes=classifier.classes_.tolist(),vocabulary={k:int(v) for k,v in vector.vocabulary_.items()},
               idf=vector.idf_.tolist(),weights=classifier.coef_.tolist(),bias=classifier.intercept_.tolist())
    # Validate portable inference against the original estimator before saving.
    for text,probs in zip(inputs[:100],classifier.predict_proba(matrix[:100])):
        kind,score=ot.predict(model,text)
        if kind!=model["classes"][int(probs.argmax())] or abs(score-probs.max())>0.0001:
            raise ValueError("Portable classifier mismatch")
    return model


def check(reserved,review,model):
    report=[]
    for r in reserved:
        out=ot.classify(r["title"],r["body"],model)
        target=review[r["id"]]
        report.append(dict(id=r["id"],title=r["title"],expected=target,full=r["full"],
                           hit=target==out["kind"],**out))
    return sorted(report,key=lambda r:(r["expected"],r["id"]))


def render(result):
    final=[r for r in result["review"] if r["id"] in result.get("final_ids",[])]
    previous=result.get("before",[])
    random_ids={row["id"] for row in previous}
    current=[r for r in result["review"] if r["id"] in random_ids]
    before_note=""
    if previous and len(current)==len(previous):
        before_note=f"""<p>Случайная подвыборка с описаниями, до уточнения правил
        {sum(x['hit'] for x in previous)} из {len(previous)}, после уточнения на тех же ID
        {sum(x['hit'] for x in current)} из {len(current)}. Эта подвыборка входит в общие результаты.</p>"""
    stats=[]
    examples=[]
    for k,name in ot.NAMES.items():
        sample=[r for r in result["review"] if r["expected"]==k]
        hits=sum(r["hit"] for r in sample)
        stats.append(f"<tr><td>{name}<td>{result['train'].get(k,0)}<td>{result['archive'].get(k,0)}"
                     f"<td>{str(hits)+' / '+str(len(sample)) if sample else 'Нет примеров'}")
        for r in sample:
            p="".join(f"<li>{escape(label)} — {amount:,} ₽" for label,amount in r["prices"])
            more=f"<details><summary>Ценовых строк {len(r['prices'])}</summary><ul>{p}</ul></details>" if p else ""
            choices="".join(f"<li>{escape(v['line'])}" for v in r.get("options",[]))
            if choices:
                more+=f"<details><summary>Варианты без единой цены · {len(r['options'])}</summary><ul>{choices}</ul></details>"
            method={"rule":"Правила","model":"Модель","review":"Отложено"}[r["method"]]
            examples.append(f"""<tr class="{'ok' if r['hit'] else 'bad'}"><td>{escape(r['id'])}{' *' if r in final else ''}
            <td>{escape(r['title'])}{more}<td>{name}<td>{ot.NAMES[r['kind']]}<td>{method}
            <td>{ot.NAMES[r['model']]} · {r['score']:.2f}""")
    return f"""<!doctype html><html lang=ru><meta charset=utf-8><title>Авито · типы предложений</title>
    <style>body{{max-width:1200px;margin:4% auto;padding:0 20px;font:16px/1.5 system-ui;color:#163855}}
    th,td{{padding:9px;text-align:left;vertical-align:top;border-bottom:1px solid #dde5ed}}
    th{{position:sticky;top:0;background:#143c56;color:white}}table{{width:100%;border-collapse:collapse}}
    .bad{{background:#ffe3d8}}summary{{cursor:pointer;color:#087267}}p{{max-width:85ch}}</style>
    <h1>Что продают на самом деле</h1><p>{result['at']} UTC · {result['total']} ID в архиве ·
    {result['full']} с описанием · {sum(result['train'].values())} в обучении · {result['memory']} МиБ пиковая память.</p>
    <p>Классы предложений дополняют классификацию комплектующих. Итог объединяет правила, модель
    и направление на проверку при сомнениях. Обучающие метки получены автоматически по тексту.
    Числа по архиву — прогнозы, включая объявления с одним заголовком.</p>
    <p>Для проверки вручную разобраны специально выбранные сложные примеры. Они исключены из обучения
    по заголовку и описанию. Это проверка конкретных случаев, по ней нельзя оценить точность на всём рынке.
    Покупка и ремонт проверяются правилами. Сводка не влияет на публикацию или пропуск карточки.</p>
    <h2>Совпадения с ручным разбором</h2>
    <p>Вся система — {sum(r['hit'] for r in result['review'])} из {len(result['review'])}.
    Только модель — {sum(r['model']==r['expected'] for r in result['review'])} из {len(result['review'])}.</p>
    <p>Последняя случайная выборка, отложенная после изменения правил — {sum(r['hit'] for r in final)}
    из {len(final)}. Редкие категории могут отсутствовать. В таблице эти ID отмечены звёздочкой.</p>
    {before_note}
    <table><tr><th>Предложение<th>Обучение<th>Прогноз в архиве<th>Совпадения / проверено
    {''.join(stats)}</table>
    <h2>Реальные примеры</h2><p>Подсветка означает несовпадение. Последняя колонка показывает прогноз
    отдельной модели до применения правил. Оценка модели не подтверждает исправность товара или цену.
    Раскрываемые суммы — кандидаты из описания за отдельные позиции, без цены обложки.</p>
    <table><tr><th>ID<th>Название<th>Ожидалось<th>Итог<th>Источник<th>Модель отдельно
    {''.join(examples)}</table></html>"""


def run(db):
    if (a.HOME/"learning"/"audit.json").exists():
        raise ValueError("Use avito_learning.py for managed models with reserved control samples")
    import psutil
    path=a.HOME/"offer-review.json"
    review=json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    if set(review.values())-set(ot.NAMES):
        raise ValueError("Unknown review class")
    rows=list(samples(db))
    train,reserved=split(rows,review)
    model=fit(train)
    checked=check(reserved,review,model)
    archive=Counter()
    temp=a.HOME/f"offer-types.{os.getpid()}.tmp"
    with temp.open("w",encoding="utf8") as out:
        for r in rows:
            pred=ot.classify(r["title"],r["body"],model)
            archive[pred["kind"]]+=1
            out.write(a.dump(dict(id=r["id"],full=r["full"],**pred))+"\n")
    temp.replace(a.HOME/"offer-types.jsonl")
    a.write("offer-model.json",json.dumps(model,ensure_ascii=False,separators=(",",":")))
    mem=psutil.Process().memory_info()
    result=dict(at=a.now(),total=len(rows),full=sum(r["full"] for r in rows),
                train=dict(Counter(r["label"] for r in train)),review=checked,archive=dict(archive),
                memory=round(getattr(mem,"peak_wset",mem.rss)/1048576,1))
    final=a.HOME/"offer-final.json"
    result["final_ids"]=json.loads(final.read_text(encoding="utf8")) if final.exists() else []
    before=a.HOME/"offer-before.json"
    if before.exists():
        result["before"]=json.loads(before.read_text(encoding="utf8"))
    a.write("offer-evaluation.json",a.dump(result))
    a.write("offer-evaluation.html",render(result))
    print({k:v for k,v in result.items() if k not in ("review","before","final_ids")})
    print("review",len(checked),"full",sum(r["full"] for r in checked),
          "correct",sum(r["hit"] for r in checked),"model",sum(r["model"]==r["expected"] for r in checked))
    print("errors",[(r["id"],r["expected"],r["kind"]) for r in checked if not r["hit"]])


if __name__=="__main__":
    for var in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[var]="1"
    if len(sys.argv)>1:
        with closing(sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro",uri=True)) as db:
            run(db)
    else:
        with closing(sqlite3.connect("")) as snapshot:
            with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True,timeout=30)) as source:
                source.backup(snapshot,pages=256)
            run(snapshot)
