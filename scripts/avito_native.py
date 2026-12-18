"""Chrome native messaging. Only the local checker determines navigation targets."""
import json
import struct
import sys
from datetime import datetime, timezone
import time
from urllib.parse import parse_qsl, urlsplit


def send(message):
    payload = json.dumps(message, ensure_ascii=False).encode()
    sys.stdout.buffer.write(struct.pack("<I", len(payload)) + payload)
    sys.stdout.buffer.flush()


def receive():
    raw = sys.stdin.buffer
    length, = struct.unpack("<I", raw.read(4))
    if length > 8_000_000:
        raise ValueError("oversized response")
    return json.loads(raw.read(length))


RETRY_SECONDS = 300


def notify_manual():
    """Sound only on the transition to an actionable check, without changing volume."""
    try:
        import winsound
        winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
    except (ImportError, RuntimeError):
        if sys.platform == "win32":
            import winsound
            winsound.MessageBeep()


def rolling_latency(replies):
    """A lone empty listing incurs the DOM retry timer, not general server latency."""
    times=[r.get("elapsed",0) for r in replies]
    worst=max(times)
    if worst>=25000 or len(replies)<3 or any(r.get("blocked") or (r.get("error") and not str(r["error"]).startswith("listing ")) for r in replies):
        return worst
    usable=[ms for r,ms in zip(replies,times) if (r.get("data") or {}).get("description")
            or (r.get("data") or {}).get("attributes")]
    return max(usable) if len(usable)==len(replies)-1 else worst


class Extension:
    """One open native port per cycle. Search cooldown follows closure. Paired detail loads share a start interval."""
    def __init__(self, delay, event=None, pending=None):
        self.delay = max(10, delay)
        self.last = None
        self.event = event or (lambda state: None)
        self.pending = dict(pending or {})
        if self.pending.get("retry_at") and self.pending.get("seconds",0)>RETRY_SECONDS:
            # Preserve elapsed time when resuming a wait scheduled by 1.8.0.
            old_due=datetime.fromisoformat(self.pending["retry_at"]).timestamp()
            due=old_due-self.pending["seconds"]+RETRY_SECONDS
            self.pending.update(seconds=RETRY_SECONDS,
                                retry_at=datetime.fromtimestamp(due,timezone.utc).isoformat(timespec="seconds"))
            self.event(self.pending)

        self.stable_pacing=False
        self.start_anchor=None
        self.progress={}
        self.collector_window=None
        self.cached={}
        self.pairing=True
        self.rolling_supported=False
        self.fast_details=not bool(self.pending)
        self.detail_start=None

    def pair(self, first, second, detail=False, extra=(), interval=None):
        """Prime concurrent reads of the same kind. Older workers only reply for the first URL."""
        from avito_hourly import trusted
        urls=[first,second,*extra]
        rolling=bool(detail and self.rolling_supported and len(urls)>2 and getattr(self,"on_part",None) and self.stable_pacing and interval and interval>=15)
        if self.pending or self.cached or len(set(urls))!=len(urls) or len(urls)>(8 if rolling else 4 if detail else 2):
            raise ValueError("Cannot overlap navigation")
        for url in urls:
            trusted(url)
        anchor=self.last
        gap=self.delay
        if detail and self.detail_start is not None:
            anchor=self.detail_start
            if interval is not None:
                gap=max(6,interval)
        if self.stable_pacing and self.start_anchor is not None:
            anchor=self.start_anchor
            gap=self.delay
        if anchor is not None:
            time.sleep(max(0,anchor+gap-time.monotonic()))
        self.detail_start=time.monotonic() if detail else None
        if self.stable_pacing:
            self.start_anchor=time.monotonic()
        self.started_at=time.time()
        send(dict(url=first,detail=detail,pairedUrl=second,rolling=rolling,period=(interval or 15)*1000,extraUrls=list(extra),streamDetails=bool(detail and getattr(self,"on_part",None)),progress=self.progress))
        reply=self.wait_reply(first,detail)
        self.last=time.monotonic()
        if "pair" not in reply:
            if detail:
                self.fast_details=False
                self.detail_start=None
            else:
                self.pairing=False
            self.cached[first]=reply
            return None
        replies=reply["pair"]
        offsets=reply.get("starts") if rolling else None
        if offsets is not None:
            if not 1<=len(replies)<=len(urls) or len(offsets)!=len(replies):
                raise ValueError("Invalid rolling response")
            self.start_anchor+=max(offsets)/1000
        elif len(replies)!=len(urls):
            if len(replies)!=2 or not detail:
                raise ValueError("Unexpected batch response length")
            # Extension 1.7 understands only the first two URLs.
            self.fast_details=False
            self.detail_start=None
        left,right=replies[0],replies[1] if len(replies)>1 else {}
        self.cached=dict(zip(urls,replies))
        if any(x.get("blocked") for x in replies):
            self.fast_details=False
            self.detail_start=None
        return dict(ms=rolling_latency(replies) if offsets else reply["elapsed"],
                    starts=offsets,wall_ms=reply["elapsed"],left=left.get("elapsed"),right=right.get("elapsed"),
                    blocked=sum(bool(x.get("blocked")) for x in replies))

    def wait_reply(self,url,detail):
        self.receiving=True
        reply=receive()
        while reply.get("manual") or "part" in reply:
            if "part" in reply:
                if not detail or not getattr(self,"on_part",None):
                    raise ValueError("Unexpected partial reply")
                self.on_part(reply["part"],reply["reply"])
                reply=receive()
                continue
            self.fast_details=False
            self.detail_start=None
            notify_manual()
            self.pending=dict(url=url,detail=detail,manual=True,
                              signal=reply.get("signal","captcha"),attempt=self.pending.get("attempt",0))
            self.event(self.pending)
            reply=receive()
        self.receiving=False
        self.rolling_supported=bool(reply.get("rollingSupported"))
        return reply

    def read(self, url, detail=False):
        from avito_hourly import trusted
        trusted(url)
        if url not in self.cached and self.last is not None:
            anchor=self.start_anchor if self.stable_pacing and self.start_anchor is not None else self.last
            time.sleep(max(0, anchor + self.delay - time.monotonic()))
        tab_retried=False
        while True:
            if self.pending.get("retry_at"):
                wait = datetime.fromisoformat(self.pending["retry_at"]).timestamp() - time.time()
                if wait > 0:
                    time.sleep(wait)
            if url in self.cached:
                reply=self.cached.pop(url)
            else:
                self.detail_start=None
                if self.stable_pacing:
                    self.start_anchor=time.monotonic()
                send(dict(url=url, detail=detail,keepNext=getattr(self,"keep_next",False),progress=self.progress))
                reply=self.wait_reply(url,detail)
                self.last=time.monotonic()
            message=str(reply.get("error","")).lower()
            # Chrome temporarily rejects a tab mutation during a drag. No
            # successful read has been delivered. Retry once at the normal pace.
            if ("tabs cannot be edited right now" in message and not tab_retried
                    and not reply.get("blocked") and not self.pending):
                tab_retried=True
                time.sleep(self.delay)
                continue
            transient=next((key for key in (
                "no tab with id","search tab unavailable","is showing error page","нет ответа вкладки",
                "net::err_connection","net::err_timed_out","net::err_internet_disconnected")
                if key in message),None)
            if not reply.get("blocked") and not transient:
                if self.pending:
                    self.pending = {}
                    self.event(None)
                break
            self.fast_details=False
            self.detail_start=None
            attempt = self.pending.get("attempt", 0) + 1
            pause = RETRY_SECONDS
            due = datetime.fromtimestamp(time.time()+pause, timezone.utc)
            self.pending = dict(url=url, detail=detail, attempt=attempt,
                                seconds=pause, signal=reply.get("signal","navigation" if transient else "restriction"), retry_at=due.isoformat(timespec="seconds"))
            if transient:
                self.pending["cause"]=transient
            self.event(self.pending)
        if not detail:
            self.filters=reply.get("filters") or {}
            if getattr(self,"require_filters",False) and not reply.get("error"):
                expected=dict(parse_qsl(urlsplit(url).query))
                required={"q","pmax","f","s"}|({"d"} if expected.get("d")=="1" else set())
                if self.filters.get("missing") or not required.issubset(self.filters.get("evidence",{})):
                    raise ValueError("filters unconfirmed")
        if reply.get("error"):
            raise ValueError(str(reply["error"])[:160])
        self.collector_window=reply.get("collectorWindow")
        if detail:
            return completed_detail(url,reply)
        final = trusted(reply["url"])
        data = reply["data"]
        self.via=reply.get("via","legacy")
        self.next_page = reply.get("nextPage")
        self.next_href = reply.get("nextHref")
        self.current_page = reply.get("currentPage")
        self.last_page = reply.get("lastPage")
        self.pager = reply.get("pager","unknown")
        actual = dict(parse_qsl(final.query))
        self.missing = [k for k,v in parse_qsl(urlsplit(url).query) if actual.get(k) != v and self.filters.get("evidence",{}).get(k) not in ("control","url","path")]
        self.final_path = final.path
        if not data and not reply.get("empty"):
            raise ValueError("unknown search layout")
        return data


def completed_detail(url,reply):
    from avito_hourly import trusted,canonical,metrics
    final=trusted(reply["url"])
    data=reply["data"]
    if canonical(final._replace(query="", fragment="").geturl().rstrip("/")) != canonical(url):
        raise ValueError("listing redirected")
    if not (data.get("description") or data.get("attributes")):
        raise ValueError("missing description and specifications")
    return metrics(data)
