"""Local daily review pass. Trains only on the pre-cutoff inventory."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import subprocess
import json
import os
import sqlite3
import sys

import avito_corrections as c
from avito_facets import inspect_offer, label

W=c.D.parent/"learning"


def load(name,default=None):
    p=W/name
    return json.loads(p.read_text(encoding="utf8")) if p.exists() else default


def save(name,obj):
    c.a.write("learning/"+name,c.a.dump(obj))


def day():
    return datetime.now(timezone(timedelta(hours=3))).date().isoformat()


def corrections(rows,protected):
    history=load("history.json",[])
    known={x["digest"] for x in history}
    for p in sorted((W/"inbox").glob("*.json"),key=lambda x:x.stat().st_mtime_ns):
        data=p.read_bytes()
        digest=sha256(data).hexdigest()
        if digest in known:
            continue
        changes=json.loads(data.decode("utf-8-sig"))
        c.validate(changes,rows,protected)
        history.append(dict(at=c.a.now(),digest=digest,changes=changes))
        known.add(digest)
    save("history.json",history)
    return {x["id"]:x for entry in history for x in entry["changes"]}


def resolve(r,edit,locked=False):
    info=inspect_offer(r["title"],r["body"])
    manual=bool(edit and edit["hash"]==c.fingerprint(r) and not locked)
    k=edit["label"] if manual else label(info)
    if locked:
        reason="Контрольная выборка"
    elif manual:
        reason="Исправление по тексту"
    elif k=="unclear":
        reason="Проверить описание" if r["full"] else "Ожидается полное описание"
    else:
        reason="Автоматически по описанию" if r["full"] else "Предварительно по выдаче"
    return dict(id=r["id"],title=r["title"],body=r["body"],full=r["full"],locked=locked,
                hash=c.fingerprint(r),label=k,reason=reason,facts=info,manual=manual)


def metrics(rows):
    result=c.scores(rows)
    result["classes"]={}
    for kind in c.ot.NAMES:
        actual=[r for r in rows if r["target"]==kind]
        result["classes"][kind]=dict(total=len(actual),**{
            key:sum(r[key]==kind for r in actual) for key in ("old","new")})
    for key in ("old","new"):
        products=[r for r in rows if r[key]=="product"]
        result[key+"_products"]=len(products)
        result[key+"_false"]=sum(r["target"]!="product" for r in products)
    return result


def passes(stats):
    if set(stats)!={"original","fresh"}:
        return False
    for x in stats.values():
        if not (x.get("total",0)>0 and x["new"]>=x["old"]
                and "raw_new" in x and "raw_old" in x and x["raw_new"]>=x["raw_old"]):
            return False
        for kind in ("broken","parts","product"):
            counts=x.get("classes",{}).get(kind)
            if not counts or counts["new"]<counts["old"]:
                return False
        if x["new_false"]*max(1,x["old_products"])>x["old_false"]*max(1,x["new_products"]):
            return False
    return True


def fingerprint(obj):
    return sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def evaluation_key(train,checks,reserved,active):
    code={name:sha256(c.Path(__file__).with_name(name).read_bytes()).hexdigest() for name in
          ("avito_learning.py","avito_train_offers.py","avito_offer_types.py",
           "avito_corrections.py","avito_facets.py","avito_preliminary.py")}
    return fingerprint(dict(code=code,train=train,active=fingerprint(active),
        tests=[(key,[(i,gold[i],c.fingerprint(rows[i])) for i in gold]) for key,rows,gold in checks],
        reserved=sorted((r["id"],c.fingerprint(r)) for r in reserved)))


def reserve(checks,blind,blind_ids,*snapshots):
    if not blind or {r["id"] for r in blind}!=set(blind_ids):
        raise ValueError("Missing or incomplete blind sample")
    ids=set().union(*(set(g) for _,_,g in checks))
    if ids.intersection(blind_ids):
        raise ValueError("Blind IDs used for model selection")
    ids.update(blind_ids)
    reserved=[rows[i] for _,rows,g in checks for i in g]
    reserved.extend(blind)
    reserved.extend(rows[i] for rows in snapshots for i in ids if i in rows)
    return ids,reserved


def verify_split(train,reserved):
    ids={r["id"] for r in reserved}
    norm=lambda s:" ".join(c.ot.normalize(s).split())
    titles={norm(r["title"]) for r in reserved}
    bodies={norm(r["body"]) for r in reserved}-{""}
    for row in train:
        if row["id"] in ids or norm(row["title"]) in titles or norm(row["body"]) in bodies:
            raise ValueError("Control sample in training data")


def archive(model):
    key=fingerprint(model)
    folder=W/"versions"
    folder.mkdir(exist_ok=True)
    name="versions/"+key+".json"
    if not (W/name).exists():
        save(name,model)
    if fingerprint(load(name))!=key:
        raise ValueError("Invalid model archive")
    return key


def run():
    frozen=load("audit.json")
    batch={r["id"] for r in frozen["rows"] if r["label"]=="unclear"}
    old=c.snapshot("classifier-input.sqlite")
    latest=c.snapshot("../learning/latest.sqlite")
    with closing(sqlite3.connect("")) as db:
        with closing(sqlite3.connect((W.parent/"market.sqlite").as_uri()+"?mode=ro",uri=True,timeout=15)) as src:
            src.backup(db,pages=128)
        current={r["id"]:r for r in c.tr.samples(db)}
    checks=[("original",old,c.read("offer-review.json")),("fresh",latest,c.read("gold.json"))]
    protected,reserved=reserve(checks,load("blind.json"),load("blind-labels.json",{}),old,latest,current)
    edits=load("verified.json",{})
    edits.update(corrections({i:current[i] for i in batch},protected))
    base={r["id"]:r for r in frozen["rows"]}
    checked=c.read("checked.json")
    labels={i:r["label"] for i,r in base.items()}
    items={i:latest[i] for i in base}
    ledger=[]
    for i in sorted(batch):
        row=resolve(current[i],edits.get(i),i in protected)
        ledger.append(row)
        if i in protected:
            continue
        items[i]=current[i]
        if row["manual"]:
            checked[i]=row["label"]
        elif row["hash"]!=base[i]["hash"]:
            checked.pop(i,None)
        labels[i]=row["label"] if row["manual"] or row["full"] else "unclear"
    for entry in c.read("feedback.json"):
        for edit in entry["changes"]:
            i=edit["id"]
            if i not in edits and i in items and i not in protected and edit["hash"]==c.fingerprint(items[i]):
                labels[i]=checked[i]=edit["label"]
    train=c.prepare(old,items,labels,checked,reserved)
    verify_split(train,reserved)
    used={r["id"] for r in train}
    training=[(r["id"],r["text"],r["label"],r["weight"]) for r in train]
    previous=load("status.json",{})
    active=c.ot.load_model(W.parent/"offer-model.json")
    if not active:
        raise ValueError("Missing deployed model")
    digest=evaluation_key(training,checks,reserved,active)
    status="unchanged"
    stats=previous.get("stats",{})
    if previous.get("digest")!=digest:
        candidate=c.tr.fit(train)
        stats={key:metrics(c.compare(rows,gold,active,candidate)) for key,rows,gold in checks}
        save("candidate-v2.json",candidate)
        accepted=passes(stats)
        record=dict(at=c.a.now(),before=archive(active),candidate=archive(candidate),
                    stats=stats,approved=accepted,digest=digest,training_ids=sorted(used))
        save("versions/"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".json",record)
        if accepted:
            save("previous.json",active)
            c.a.write("offer-model.json",c.a.dump(candidate))
            active=candidate
            digest=evaluation_key(training,checks,reserved,active)
            status="installed"
        else:
            status="rejected"
    for row in ledger:
        row["trained"]=row["id"] in used
        row["prediction"]=c.ot.classify(row["title"],row["body"],active)["kind"]
        facts=row["facts"]
        row["reason"]+=" · "+facts["composition"]+" · "+facts["condition"]
    info=dict(date=day(),at=c.a.now(),status=status,stats=stats,digest=digest,train=len(train),
              active=fingerprint(active),protected=len(protected),
              total=len(ledger),full=sum(r["full"] for r in ledger),manual=sum(r["manual"] for r in ledger),
              trained=sum(r["trained"] for r in ledger),counts=dict(Counter(r["label"] for r in ledger)))
    report=dict(info,rows=ledger,names=c.ot.NAMES)
    save("review.json",report)
    template=c.Path(__file__).with_name("avito_corrections.html").read_text(encoding="utf8")
    template=template.replace("const s=data.stats[id];","const s=data.stats[id];if(!s)continue;")
    template=template.replace("Перед закрытием","Для ежедневного обучения положите скачанный JSON в папку learning/inbox. Перед закрытием")
    template=template.replace("add(a,'h3',r.title)","add(a,'h3',r.title);const f=add(a,'details','');add(f,'summary','Состав, состояние и цены');add(f,'pre',JSON.stringify(r.facts,null,2))")
    c.a.write("learning/review.html",template.replace("__DATA__",json.dumps(report,ensure_ascii=False).replace("<","\\u003c")))
    save("status.json",info)
    save(day()+".json",info)
    return info


def launch():
    """Never send trainer output to Native Messaging or wait for sklearn."""
    if not (W/"audit.json").exists() or load("status.json",{}).get("date")==day():
        return
    subprocess.Popen([sys.executable,"-X","utf8",__file__],stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


def scheduled():
    if not (W/"audit.json").exists():
        return
    (W/"inbox").mkdir(exist_ok=True)
    with closing(sqlite3.connect(W/"lock.sqlite",timeout=0)) as gate:
        try:
            gate.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return
        if load("status.json",{}).get("date")==day():
            return
        try:
            return run()
        except Exception as exc:
            save("error.json",dict(at=c.a.now(),error=str(exc)))
            raise


if __name__=="__main__":
    for var in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[var]="1"
    print(scheduled())
