"""Chrome native messaging. Only the local checker determines navigation targets."""
import json
import struct
import sys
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


class Extension:
    def __init__(self, delay):
        self.delay = max(10, delay)
        self.last = 0

    def read(self, url, detail=False):
        from __main__ import Blocked, trusted, canonical, metrics
        trusted(url)
        time.sleep(max(0, self.last + self.delay - time.monotonic()))
        self.last = time.monotonic()
        send(dict(url=url, detail=detail))
        reply = receive()
        if reply.get("blocked"):
            raise Blocked("Chrome: доступ ограничен")
        if reply.get("error"):
            raise RuntimeError(str(reply["error"])[:160])
        final = trusted(reply["url"])
        data = reply["data"]
        if detail:
            if canonical(final._replace(query="", fragment="").geturl().rstrip("/")) != canonical(url):
                raise ValueError("listing redirected")
            if not (data.get("description") or data.get("attributes")):
                raise ValueError("missing description and specifications")
            return metrics(data)
        actual = dict(parse_qsl(final.query))
        self.missing = [k for k,v in parse_qsl(urlsplit(url).query) if actual.get(k) != v]
        self.final_path = final.path
        if not data and not reply.get("empty"):
            raise ValueError("unknown search layout")
        return data
