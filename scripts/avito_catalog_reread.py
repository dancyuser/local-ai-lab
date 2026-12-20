"""Classify missing or stale card evidence at the original snapshot time."""
from datetime import datetime, timedelta, timezone


def _stamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("Time zone required")
    return stamp.astimezone(timezone.utc)


def reason(row, now):
    """Return one actionable reason for a visible listing, without scheduling I/O."""
    if row.get("status") != "в выдаче":
        return None
    if row.get("card_price_conflict"):
        return "Цена в выдаче расходится с карточкой"
    if row.get("pending"):
        return "Карточка ожидает обработки"
    if not row.get("detail_at") or (row.get("offer_type") or {}).get("source") != "detail":
        return "Нет прочитанного описания"
    invalid = "Перепроверить время наблюдения"
    try:
        if now.utcoffset() is None:
            return invalid
        end = now.astimezone(timezone.utc)
        read = _stamp(row["detail_at"])
        seen = _stamp(row["last_seen"]) if "last_seen" in row else end
        changed = row.get("price_changed_at")
        change = _stamp(changed) if changed is not None else None
        if read > end or seen > end or (change is not None and change > end):
            return invalid
        if change is not None and change > read:
            return "Цена изменилась после чтения карточки"
        if end - seen > timedelta(days=1):
            return "Проверить актуальность выдачи"
        if end - read > timedelta(days=1):
            return "Описание старше 24 часов"
    except (AttributeError, TypeError, ValueError, OverflowError):
        return invalid
    return None
