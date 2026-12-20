"""Local feedback on a frozen batch. Run without --publish for a dry run."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

import avito_hourly as a
import avito_offer_types as ot
import avito_train_offers as tr

D = a.HOME / "corrections-v1"


def read(name):
    return json.loads((D/name).read_text(encoding="utf8"))


def snapshot(name):
    with closing(sqlite3.connect((D/name).as_uri()+"?mode=ro",uri=True)) as conn:
        return {r["id"]:r for r in tr.samples(conn)}


def fingerprint(r):
    return sha256((r["title"]+"\0"+r["body"]).encode()).hexdigest()


def infer(r):
    t=ot.normalize(r["title"]).strip()
    body=ot.normalize(r["body"])
    flags,_=ot.cues(t,body)
    if flags:
        return flags[0],"Прямые признаки в тексте"
    if re.search(r"под донор|разбираю на|под разборку",t+" "+body[:180]):
        return "parts","Разборка на детали"
    if re.search(r"перестал[ао]? работать|сгорел[аи]? (?:чип|контроллер)|отказ кулера|не дает изображение",t+" "+body[:300]):
        return "broken","Указан дефект"
    if re.search(r"^(?:сжо\b|thermalright\b|башенный кулер|задняя планка|рамка крепления|усиленный vrm|водяное охлаждение|система (?:жидкостного|водяного)|i/o заглушка)",t):
        return "accessory","Тип охлаждения или крепления"
    if re.search(r"^(?:apple )?(?:imac|macbook|thinkpad|acer travelmate)\b",t):
        return "system","Линейка готовых компьютеров"
    priced=set()
    for line in body.splitlines():
        if ot.EXCLUDE_PRICE.search(line) or re.search(r"гарант|месяц|рассроч|подписк|настройк|предоплат",line):
            continue
        if re.search(r"(?:цена\s*[:=-]?\s*|[-=]\s*)\d[\d ]{2,6}\s*(?:руб|[рp₽])(?:\W|$)",line):
            priced.add(line.strip())
    if len(priced)>=2 and re.search(r"процессоры|цены|на выбор|прайс|ассортимент|материнские платы",t+" "+body[:160]):
        return "multi","Несколько строк с ценами в перечне"
    if re.search(r"с дефектом|сломанная|не выдает картинку|перестал[ао]? включаться",t+" "+body[:120]):
        return "broken","Явное описание поломки"
    if re.search(r"(?:основа для пк|платформа для пк|сборка на (?!чипсете)|(?:одним|единым|продам|отдаю|продаю|отдам|продажа) комплектом\b|готовый серверный комплект|состав лота входят|плата с (?:серверным )?процессором)",t+" "+body[:120]) or re.search(r"(?:x99|х99|плата|материнка).{0,30}(?:\+\s*\d+\s*(?:gb|гб)|[еe]5[- ]?\d{4}\s*v[34]| 2\d{3}v[34])",t):
        return "bundle","Связка компонентов"
    if re.search(r"цены? (?:на|за) (?:кажд|разн)|в ассортименте|в разбор|на выбор|прайс|распродажа|процессоры|материнские платы|комплектующие",t+" "+body[:180]) or len(ot.RUB.findall(body))>=2:
        return "unclear","Сверить состав и привязку цен"
    if re.search(r"(?:плата|материнка|x99|х99|мат\. плата).{0,34}(?:с (?:\d )?(?:проц|кулер)|[, ]+процессор|\+\s*(?:e5|cpu|intel))",t) or re.search(r"(?:ddr|память|озу).{0,35}\b[2348]\s*[хx*×]\s*(?:4|8|16|32|64)\b",t) or re.search(r"прода[юм] (?:заводской )?(?:комплект|связку)\b",body[:160]):
        return "bundle","Несколько компонентов или модулей"
    if re.search(r"^(?:райзер|задняя панель|корпус (?:для )?пк|блок питания |модуль tpm|рамка для|крепеж для)",t):
        return "accessory","Периферия или крепление"
    if re.search(r"не провер|не знаю|только обмен|запчаст|проблем|неисправ|сломан|дефект|донор|ремонт|только короб|комплект\b(?!е|ация| поставки)|кулер|радиатор|охлажден|корпус|заглуш|кабел|переходник|[+]",t+" "+body[:350]):
        return "unclear","Проверить состояние или состав"
    if re.search(r"(?:материнская плата|мат\. ?плата|материнка|процессор\b|память|ddr[345]|xeon|epyc|rtx|gtx|видеокарта|ssd|supermicro|(?:х|x)99|huananzhi|ryzen|rdimm|pc[34]-|модуль памяти|[еe]5[- ]?\d{4}|core i[3579]|rx\s*\d{4}|мат плата|socket|lga\s*2011)",t) and re.search(r"\d{2}",t):
        return "product","Модель компонента в заголовке"
    return "unclear","Недостаточно данных" if not r["full"] else "Неясный тип предложения"


def validate(changes,items,protected):
    out={}
    for x in changes:
        i=x["id"]
        if (i not in items or i in protected or i in out or x["label"] not in ot.NAMES
                or x["hash"]!=fingerprint(items[i])):
            raise ValueError(f"Недопустимое исправление {i}")
        out[i]=x["label"]
    return out


def prepare(old,items,labels,checked,reserved):
    title={r["group"] for r in reserved}
    body={ot.normalize(r["body"]).strip() for r in reserved}
    blocked={r["id"] for r in reserved}
    groups={}
    for i,r in old.items():
        r=items.get(i,r)
        if (i in blocked or not r["group"] or r["group"] in title or
                (r["body"].strip() and ot.normalize(r["body"]).strip() in body)):
            continue
        k=labels[i] if i in labels else ot.weak_label(r["title"],r["body"])
        if not k or (k=="unclear" and i in labels and i not in checked):
            continue
        rank=3 if i in checked else 2 if i in labels else 1
        groups.setdefault(r["group"],[]).append(dict(r,label=k,rank=rank,weight={1:1,2:1.5,3:4}[rank]))
    train=[]
    for group in groups.values():
        best=max(group,key=lambda r:(r["rank"],r["full"]))
        if any(r["rank"]==best["rank"] and r["label"]!=best["label"] for r in group):
            continue
        train.append(best)
    counts=Counter(r["label"] for r in train)
    return [r for r in train if counts[r["label"]]>=3]


def compare(rows,gold,before,after):
    """Every labeled ID counts, including variants with matching text prefixes."""
    result=[]
    for i,target in gold.items():
        r=rows[i]
        b,c=(ot.classify(r["title"],r["body"],m) for m in (before,after))
        result.append(dict(id=i,title=r["title"],target=target,old=b["kind"],new=c["kind"],
                           raw_old=b["model"],raw_new=c["model"]))
    return result


def scores(rows):
    return dict(total=len(rows),**{key:sum(r[key]==r["target"] for r in rows)
                                  for key in ("old","new","raw_old","raw_new")})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--feedback",type=Path)
    parser.add_argument("--publish",action="store_true")
    args=parser.parse_args()
    if args.publish and (a.HOME/"learning"/"audit.json").exists():
        raise ValueError("Managed model: submit corrections via learning/inbox")
    old=snapshot("classifier-input.sqlite")
    latest=snapshot("latest.sqlite")
    before=read("offer-model.json")
    review=read("offer-review.json")
    gold=read("gold.json")
    with (D/"offer-types.jsonl").open(encoding="utf8") as stream:
        batch=[r["id"] for r in map(json.loads,stream) if r["kind"]=="unclear"]
    items={i:latest[i] for i in batch}
    assert len(items)==len(batch)==1390
    protected=set(review)|set(gold)
    checked=read("checked.json")
    history=read("feedback.json") if (D/"feedback.json").exists() else []
    if args.feedback:
        history.append(dict(at=a.now(),changes=json.loads(args.feedback.read_text(encoding="utf-8-sig"))))
    for entry in history:
        checked.update(validate(entry["changes"],items,protected))
    if protected.intersection(checked) or not set(checked)<=items.keys() or not set(checked.values())<=ot.NAMES.keys():
        raise ValueError("Invalid training labels")
    labels={}
    ledger=[]
    for i,r in items.items():
        k,why=infer(r)
        if i in checked:
            k,why=checked[i],"Исправление по тексту"
        if i in protected:
            k,why=gold.get(i,review.get(i)),"Контрольная выборка"
        labels[i]=k
        ledger.append(dict(id=i,title=r["title"],body=r["body"],full=r["full"],hash=fingerprint(r),
                           label=k,reason=why,locked=i in protected))
    reserved=[old[i] for i in review]+[latest[i] for i in gold]
    train=list(tr.independent(prepare(old,items,labels,checked,reserved),reserved))
    model=tr.fit(train)
    used={r["id"] for r in train}
    for row in ledger:
        row["prediction"]=ot.classify(row["title"],row["body"],model)["kind"]
        row["trained"]=row["id"] in used
    results=dict(fresh=compare(latest,gold,before,model),original=compare(old,review,before,model))
    stats={k:scores(v) for k,v in results.items()}
    for key,is_new in [("unseen",True),("expanded",False)]:
        stats[key]=scores([r for r in results["fresh"] if (r["id"] not in old)==is_new])
    print(stats,Counter(labels.values()),len(train),len(used&items.keys()),len(used&checked.keys()),flush=True)
    print("manual",Counter(r["label"] for r in train if r["rank"]==3))
    report=dict(names=ot.NAMES,at=a.now(),stats=stats,results=results,train=len(train),rows=ledger)
    template=Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    html=template.replace("__DATA__",json.dumps(report,ensure_ascii=False).replace("<","\\u003c"))
    a.write("corrections-v1/preview.html",html)
    a.write("corrections-v1/preview.json",a.dump(report))
    a.write("corrections-v1/candidate.json",a.dump(model))
    if args.publish:
        if any(v["new"]<v["old"] for v in (stats["fresh"],stats["original"])):
            raise ValueError("Regression on held-out data")
        active=ot.load_model(a.HOME/"offer-model.json")
        if active:
            for rows,targets in ((latest,gold),(old,review)):
                current=scores(compare(rows,targets,active,model))
                if current["new"] < current["old"]:
                    raise ValueError("Regression against deployed model")
        a.write("corrections-v1/feedback.json",a.dump(history))
        a.write("corrections-v1/review.html",html)
        a.write("corrections-v1/audit.json",a.dump(report))
        a.write("offer-model.json",a.dump(model))


if __name__=="__main__":
    for var in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[var]="1"
    main()
