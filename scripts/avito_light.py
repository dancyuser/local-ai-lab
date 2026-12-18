"""Offline classification experiment. No automatic market decisions or browser reads."""
import os

from collections import Counter
from contextlib import closing
from html import escape
import json
import re
import sqlite3
import avito_hourly as a

LABELS={"cpu":"Процессор","board":"Плата","ram":"ОЗУ","gpu":"Видеокарта","ssd":"SSD"}


def label(attributes):
    text=attributes.casefold()
    rules={"gpu":r"модель:?\s*(?:nvidia|amd|geforce|radeon|quadro|rtx|gtx)",
           "cpu":r"линейка:|количество ядер:|число ядер:",
           "ram":r"объём одного модуля|тип: ddr[345]|форм-фактор: (?:so-?|r|lr)?dimm",
           "board":r"чипсет:|тип поддерживаемой памяти:",
           "ssd":r"тип: ssd"}
    matches=[k for k,v in rules.items() if re.search(v,text)]
    return matches[0] if len(matches)==1 else None


def train(db):
    for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[key]="1"
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import classification_report
    from sklearn.pipeline import make_pipeline
    from avito_preliminary import preview,suggest
    import psutil
    examples={}
    ambiguous=set()
    for row in db.execute("""SELECT json_extract(d.data,'$.currentTitle'),json_extract(d.data,'$.attributes')
            FROM details d JOIN (SELECT id,max(run) run FROM details GROUP BY id) t USING(id,run)"""):
        title=" ".join((row[0] or "").casefold().split())
        category=label(row[1] or "")
        if not category or not title or suggest(title) in ("system","accessory","bundle") or preview(title,"")[0]:
            continue
        if examples.get(title,category)!=category:
            ambiguous.add(title)
        examples[title]=category
    counts=Counter(k for t,k in examples.items() if t not in ambiguous)
    data={t:k for t,k in examples.items() if t not in ambiguous and counts[k]>=15}
    if len(set(data.values()))<2:
        raise ValueError("Недостаточно примеров для двух категорий")
    train_x,test_x=train_test_split(sorted(data),stratify=[data[t] for t in sorted(data)],
                                    test_size=0.25,random_state=42)
    model=make_pipeline(TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,max_features=25000),
                        LogisticRegression(max_iter=180,class_weight="balanced"))
    model.fit(train_x,[data[t] for t in train_x])
    truth=[data[t] for t in test_x]
    pred=model.predict(test_x)
    scores=model.predict_proba(test_x).max(axis=1)
    metrics=classification_report(truth,pred,output_dict=True,zero_division=0)
    threshold=0.8
    high=int(sum(scores>=threshold))
    correct=int(sum((scores>=threshold)&(pred==truth)))
    baseline=sum(suggest(t)==y for t,y in zip(test_x,truth))/len(truth)
    rows=[]
    for lid,raw in db.execute("""SELECT id,raw FROM inbox JOIN qualified USING(id)
                WHERE checked=0 OR failed<>0"""):
        x=json.loads(raw)
        title=x.get("title") or ""
        risk,kit,offers=preview(title,x.get("excerpt") or "")
        if risk or kit or len(offers)>1 or suggest(title) in ("bundle","system","accessory"):
            continue
        rows.append((lid,title,suggest(title)))
    hints=[]
    for start in range(0,len(rows),128):
        batch=rows[start:start+128]
        for (lid,title,rule),probs in zip(batch,model.predict_proba([t for _,t,_ in batch])):
            top=int(probs.argmax())
            if probs[top]>=threshold and rule!=model.classes_[top]:
                hints.append(dict(id=lid,title=title,rule=rule,model=str(model.classes_[top]),score=round(float(probs[top]),3)))
    memory=psutil.Process().memory_info()
    report=dict(at=a.now(),train=len(train_x),test=len(test_x),classes=dict(Counter(data.values())),
                metrics=metrics,baseline=baseline,high=high,correct=correct,hints=hints,
                peak_mb=round(getattr(memory,"peak_wset",memory.rss)/1048576,1))
    a.write("light-model.json",a.dump(report))
    samples="".join(f"""<tr><td>{escape(r['title'])}<td>{escape(r['rule'])}
        <td>{LABELS[r['model']]}<td>{r['score']}""" for r in hints)
    a.write("light-model.html",f"""<!doctype html><html lang=ru><meta charset=utf-8>
    <title>Авито · проверка классификации</title><style>body{{margin:5%;font:16px/1.55 system-ui;color:#173852}}
    td,th{{padding:8px;text-align:left}}th{{background:#134455;color:white}}tr:nth-child(even){{background:#eef5f7}}</style>
    <h1>Проверка классификации по заголовку</h1><p>{report['at']} UTC · обучение {len(train_x)} · проверка {len(test_x)}.
    Разметка получена автоматически из характеристик. Сравнение по совпадению с этой разметкой.
    Правила {baseline:.1%}, модель {metrics['accuracy']:.1%}. При оценке от 0,8 совпало {correct} из {high}.</p>
    <p>Категории обучения — {', '.join(LABELS[k] for k in report['classes'])}.
    Пиковая память процесса {report['peak_mb']} МиБ. Предложения к проверке не меняют очередь или публикацию.</p>
    <h2>Расхождения с правилами · {len(hints)}</h2>
    <table><tr><th>Заголовок<th>Правила<th>Модель<th>Оценка{samples}</table></html>""")
    print(len(train_x),len(test_x),report["classes"],baseline,metrics["accuracy"],high,correct,len(hints),report["peak_mb"])


if __name__=="__main__":
    with closing(sqlite3.connect((a.HOME/"market.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        train(db)
