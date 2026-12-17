"""Interpret visible Avito dates relative to the actual reading in Moscow."""
from datetime import datetime, timedelta, timezone
import re

MSK = timezone(timedelta(hours=3))
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
LABEL = re.compile(r"(сегодня|вчера|(\d{1,2}) ("+"|".join(MONTHS)+r")(?: (\d{4}))?)(?: (?:в )?(\d{1,2}):(\d{2}))?")


def publication(label, observed):
    text = " ".join(str(label or "").lower().strip("· \n").split())
    match = LABEL.fullmatch(text)
    if not match or not observed:
        return {}
    try:
        ref = datetime.fromisoformat(observed)
        if ref.tzinfo is None:
            return {}
        ref = ref.astimezone(MSK)
        word, day, month, year, hour, minute = match.groups()
        if day:
            m = MONTHS.index(month)+1
            y = int(year) if year else ref.year-int((m,int(day))>(ref.month,ref.day))
            value = datetime(y,m,int(day),tzinfo=MSK)
        else:
            value = ref - timedelta(days=int(word=="вчера"))
        value = value.replace(hour=int(hour or 0), minute=int(minute or 0), second=0, microsecond=0)
        if value>ref+timedelta(minutes=2):
            return {}
        result = dict(published_date=value.date().isoformat(),published_precision="day")
        if hour is not None:
            result.update(published_at=value.isoformat(timespec="minutes"),published_precision="minute")
        return result
    except (ValueError,TypeError,OverflowError):
        return {}
