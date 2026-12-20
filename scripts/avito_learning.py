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
        result["classes"][kind]=dict(total=len(actual),
            distinct=len({r.get("signature",i) for i,r in enumerate(actual)}),
            false_products=sum(r["new"]=="product" and kind!="product" for r in actual),
            introduced=sum(r["new"]=="product" and kind!="product" and r["old"]!="product" for r in actual),**{
            key:sum(r[key]==kind for r in actual) for key in ("old","new")})
    for key in ("old","new"):
        products=[r for r in rows if r[key]=="product"]
        result[key+"_products"]=len(products)
        result[key+"_false"]=sum(r["target"]!="product" for r in products)
    return result


def compare(rows,gold,before,after):
    # A repeated text prefix does not justify silently dropping a different ID.
    if not set(gold.values()) <= c.ot.NAMES.keys():
        raise ValueError("Unknown control label")
    result=[]
    for i,target in sorted(gold.items()):
        r=rows[i]
        old,new=(c.ot.classify(r["title"],r["body"],m) for m in (before,after))
        result.append(dict(target=target,old=old["kind"],new=new["kind"],
                           raw_old=old["model"],raw_new=new["model"],signature=r["text"][:150]))
    return metrics(result)


CRITICAL = ("broken", "parts", "product")


def passes(stats):
    if set(stats)!={"original","fresh"}:
        return False
    improved=False
    for x in stats.values():
        if not (x.get("total",0)>0 and x["new"]>=x["old"]
                and "raw_new" in x and "raw_old" in x and x["raw_new"]>=x["raw_old"]):
            return False
        improved |= x["new"]>x["old"]
        if set(x.get("classes",{}))!=set(c.ot.NAMES):
            return False
        for kind in CRITICAL:
            counts=x.get("classes",{}).get(kind)
            if not counts or counts.get("distinct",0)<1 or counts["new"]<counts["old"]:
                return False
        for kind,counts in x["classes"].items():
            if counts.get("introduced")!=0:
                return False
            if kind in ("parts","broken","box","service","wanted") and counts.get("false_products")!=0:
                return False
        if (x["new_false"]>x["old_false"] or
                x["new_false"]*max(1,x["old_products"])>x["old_false"]*max(1,x["new_products"])):
            return False
    return improved


def fingerprint(obj):
    return sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def code_key():
    return fingerprint({name:sha256(c.Path(__file__).with_name(name).read_bytes()).hexdigest() for name in
          ("avito_learning.py","avito_train_offers.py","avito_offer_types.py",
           "avito_corrections.py","avito_facets.py","avito_preliminary.py","avito_quality.py")})


def control_key():
    return fingerprint([c.read("offer-review.json"),c.read("gold.json"),
                        load("blind-labels.json"),load("blind.json")])


def evaluation_key(train,checks,reserved,active):
    return fingerprint(dict(code=code_key(),train=train,active=fingerprint(active),
        tests=[(key,[(i,gold[i],c.fingerprint(rows[i])) for i in gold]) for key,rows,gold in checks],
        reserved=sorted((r["id"],c.fingerprint(r)) for r in reserved)))


def reserve(checks,blind,blind_ids,*snapshots):
    if not blind or len(blind)!=len(blind_ids) or {r["id"] for r in blind}!=set(blind_ids):
        raise ValueError("Missing or incomplete blind sample")
    ids=set().union(*(set(g) for _,_,g in checks))
    if len(ids)!=sum(len(g) for _,_,g in checks):
        raise ValueError("Overlapping model-selection IDs")
    if ids.intersection(blind_ids):
        raise ValueError("Blind IDs used for model selection")
    ids.update(blind_ids)
    reserved=[rows[i] for _,rows,g in checks for i in g]
    reserved.extend(blind)
    reserved.extend(rows[i] for rows in snapshots for i in ids if i in rows)
    return ids,reserved


def verify_split(train,reserved):
    if sum(1 for _ in c.tr.independent(train,reserved))!=len(train):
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


def archived(key):
    if not isinstance(key,str) or len(key)!=64 or any(ch not in "0123456789abcdef" for ch in key):
        raise ValueError("Invalid model digest")
    model=load("versions/"+key+".json")
    if not model or fingerprint(model)!=key:
        raise ValueError("Missing or altered model")
    c.ot.predict(model,"model check")
    return model


def rollback(previous,reason):
    # Only an explicitly linked, hash-checked predecessor is safe to restore.
    before=previous["fallback"]
    model=archived(before)
    blocked=set(load("blocked.json",[]))
    blocked.add(previous["active"])
    save("blocked.json",sorted(blocked))
    c.a.write("offer-model.json",c.a.dump(model))
    info=dict(at=c.a.now(),date=day(),status="rolled_back",reason=reason,
              before=previous["active"],active=before,code=code_key())
    save("status.json",info)
    save(day()+".json",info)
    return info


def check_active(previous,active,checks):
    try:
        c.ot.predict(active,"model check")
    except (KeyError,ValueError,IndexError,TypeError,AttributeError):
        if previous.get("fallback") and previous.get("active"):
            return rollback(previous,"missing_or_invalid")
        raise ValueError("Missing deployed model and no verified fallback")
    if previous.get("active") and previous["active"]!=fingerprint(active):
        # A different valid model may be a manual update, never overwrite it.
        raise ValueError("Deployed model differs from recorded version")
    if previous.get("fallback"):
        before=archived(previous["fallback"])
        for _,rows,gold in checks:
            stats=compare(rows,gold,before,active)
            if any(x["introduced"] for x in stats["classes"].values()):
                return rollback(previous,"new_false_product")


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
    previous=load("status.json",{})
    active=c.ot.load_model(W.parent/"offer-model.json")
    recovery=check_active(previous,active,checks)
    if recovery:
        return recovery
    # Post-cutoff rows are available for review only. The frozen training
    # inventory stays closed even when a new review is submitted.
    recent={i for i,r in current.items() if i not in old and i not in protected
            and r["full"] and label(inspect_offer(r["title"],r["body"])) in
            ("unclear","parts","broken","multi","box","wanted","service")}
    batch.update(recent)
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
        elif i not in base or row["hash"]!=base[i]["hash"]:
            checked.pop(i,None)
        labels[i]=row["label"] if row["manual"] or row["full"] else "unclear"
    for entry in c.read("feedback.json"):
        for edit in entry["changes"]:
            i=edit["id"]
            if i not in edits and i in items and i not in protected and edit["hash"]==c.fingerprint(items[i]):
                labels[i]=checked[i]=edit["label"]
    pool=c.prepare(old,items,labels,checked,reserved)
    train=list(c.tr.independent(pool,reserved))
    verify_split(train,reserved)
    used={r["id"] for r in train}
    training=[(r["id"],r["text"],r["label"],r["weight"]) for r in train]
    fallback=previous.get("fallback")
    digest=evaluation_key(training,checks,reserved,active)
    status="unchanged"
    stats=previous.get("stats",{})
    if previous.get("digest")!=digest:
        candidate=c.tr.fit(train)
        stats={key:compare(rows,gold,active,candidate) for key,rows,gold in checks}
        save("candidate-v2.json",candidate)
        accepted=passes(stats) and fingerprint(candidate) not in load("blocked.json",[])
        record=dict(at=c.a.now(),before=archive(active),candidate=archive(candidate),
                    stats=stats,approved=accepted,digest=digest,training_ids=sorted(used))
        save("versions/"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".json",record)
        if accepted:
            fallback=record["before"]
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
              active=fingerprint(active),fallback=fallback,code=code_key(),controls=control_key(),
              protected=len(protected),
              recent_review_only=len(recent),excluded_related=len(pool)-len(train),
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
