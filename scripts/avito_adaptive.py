"""Detail read priorities. Advisory deadlines do not change price eligibility."""
from datetime import datetime, timezone
from functools import lru_cache
import json

WINDOWS = {
    18:(1,"Строгий отбор, обновить до истечения суток"),
    22:(1,"Перспективное предложение, перепроверить состояние"),
    24:(2,"Целевая модель, обновлять ежедневно"),
    48:(3,"Комплект или ассортимент, сверить состав и цены"),
    168:(4,"Фоновая повторная проверка"),
}


def _stamp(value):
    try:
        dt=datetime.fromisoformat(value)
        return dt.timestamp() if dt.utcoffset() is not None else 0
    except (TypeError,ValueError,OverflowError,OSError):
        return 0


def _iso(ts):
    return datetime.fromtimestamp(ts,timezone.utc).isoformat()


def plan(row,tier,now):
    """Snapshot-only schedule. Real admission also requires a free slot and no run lockout."""
    if now.utcoffset() is None:
        raise ValueError("Expected timezone-aware clock")
    clock=now.timestamp()
    seen=_stamp(row.get("last_seen"))
    if tier=="archive" or row.get("status")!="в выдаче" or not clock-86400<=seen<=clock:
        return dict(priority=5,due=False,deadline=None,reason="Дождаться появления в выдаче",interval_hours=None)
    read=_stamp(row.get("detail_at"))
    changed=_stamp(row.get("price_changed_at"))
    if read<changed<=seen:
        return dict(priority=0,due=True,deadline=_iso(changed),reason="Цена изменилась",interval_hours=0)
    if row.get("pending") or not read:
        return dict(priority=0,due=True,deadline=_iso(seen),reason="Новое или изменённое объявление",interval_hours=0)
    if read>clock or changed>clock:
        return dict(priority=5,due=False,deadline=None,reason="Проверить время наблюдения",interval_hours=None)
    # Previously promising or strict items enter the reread tier after expiry.
    # Preserve their priority without extending the life of the old price.
    from avito_price_audit import PATTERNS
    facts=row.get("offer_facts") or {}
    expired_target=(tier=="reread" and row.get("matched") and
                    row.get("target") in PATTERNS and
                    facts.get("composition")=="product" and
                    facts.get("condition") in ("working","unknown") and
                    not (row.get("catalog_lot") or row.get("catalog_multi") or row.get("risk_hint")
                         or row.get("attribute_conflict") or facts.get("defect")))
    if tier=="strict":
        hours=18
    elif tier=="promising" or expired_target:
        hours=22
    elif tier=="excluded":
        hours=168
    elif tier in ("lot","multi") or row.get("catalog_lot") or row.get("catalog_multi"):
        hours=48
    elif row.get("matched") and row.get("target") not in (None,"other") and row.get("category") in ("gpu","cpu","board","ssd","ram"):
        hours=24
    else:
        hours=168
    priority,reason=WINDOWS[hours]
    if expired_target:
        reason="Целевая модель, обновить просроченное описание"
    deadline=read+hours*3600
    return dict(priority=priority,due=deadline<=clock,deadline=_iso(deadline),reason=reason,interval_hours=hours)


@lru_cache(maxsize=1)
def _load(path,mtime):
    data=json.loads(path.read_text(encoding="utf8"))
    hints={}
    for row in data["rows"]:
        hours=row.get("adaptive",{}).get("interval_hours")
        if type(hours) is int and hours in WINDOWS:
            hints[row["id"]]=(row["title"],row["price"],hours)
    return _stamp(data["at"]),hints


def catalog_hints(path,clock):
    """No high priority from missing, corrupt or old reports."""
    try:
        stamp,hints=_load(path,path.stat().st_mtime_ns)
        if clock-86400<=stamp<=clock:
            return hints
    except (OSError,ValueError,KeyError,AttributeError,TypeError):
        pass
    return {}


def record_outcome(log,job,saved):
    """Count executed weighted jobs only, including failures and fallback slots."""
    summary=log.setdefault("_adaptive_reads",{})
    group=summary.setdefault(job["slot"],{})
    window=str(job.get("interval_hours","unknown"))
    outcome=group.setdefault(window,{"saved":0,"failed":0})
    outcome["saved" if saved else "failed"]+=1
