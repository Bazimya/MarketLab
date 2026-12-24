"""The small web service that receives the MT5 script's messages (POST /feed/v1/bars).

It runs as its own systemd service (deploy/marketlab-feed.service) beside the dashboard, behind the same
HTTPS web server. Python's standard library only. Every request must carry the feed key
(header X-MarketLab-Key); messages are size-limited, rate-limited, and checked field by field in
marketlab/live/feed.py. Nothing here can place an order or talk to the broker: it only receives prices.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from marketlab.live import key as feed_key
from marketlab.live.feed import MAX_MESSAGE_BYTES, FeedRejected, LiveStore
from marketlab.timeutils import ServerClock

log = logging.getLogger("marketlab.feed")

PATH = "/feed/v1/bars"
HEALTH = "/feed/v1/health"
MAX_REQUESTS_PER_MINUTE = 120          # the script sends 12 a minute
MAX_BAD_KEYS_PER_MINUTE = 10           # then every request is refused for a minute


class Limiter:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: deque[float] = deque()
        self.bad_keys: deque[float] = deque()
        self.locked_until = 0.0

    @staticmethod
    def _trim(q: deque[float], now: float) -> None:
        while q and q[0] < now - 60:
            q.popleft()

    def allow(self, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        with self.lock:
            if now < self.locked_until:
                return False
            self._trim(self.requests, now)
            if len(self.requests) >= MAX_REQUESTS_PER_MINUTE:
                return False
            self.requests.append(now)
            return True

    def bad_key(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self.lock:
            self._trim(self.bad_keys, now)
            self.bad_keys.append(now)
            if len(self.bad_keys) >= MAX_BAD_KEYS_PER_MINUTE:
                self.locked_until = now + 60
                self.bad_keys.clear()


def make_handler(store: LiveStore, live_dir: Path, clock: ServerClock, instrument: str, limiter: Limiter):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MarketLabFeed"
        sys_version = ""

        def log_message(self, fmt: str, *args) -> None:       # no request lines with addresses in the journal
            return

        def _reply(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == HEALTH:
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != PATH:
                self._reply(404, {"error": "not found"})
                return
            if not limiter.allow():
                self._reply(429, {"error": "too many requests; wait a minute"})
                return
            if not feed_key.check_key(live_dir, self.headers.get("X-MarketLab-Key")):
                limiter.bad_key()
                self._reply(401, {"error": "wrong or missing feed key"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_MESSAGE_BYTES:
                self._reply(413, {"error": f"message must be 1 to {MAX_MESSAGE_BYTES} bytes"})
                return
            try:
                message = json.loads(self.rfile.read(length).decode("utf-8"))
                receipt = store.accept_message(message, clock, instrument)
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._reply(400, {"error": "the message is not valid JSON"})
                return
            except FeedRejected as exc:
                self._reply(422, {"error": str(exc)})
                return
            except Exception:                                   # never leak internals to the caller
                log.exception("feed message failed")
                self._reply(500, {"error": "the server could not store the message"})
                return
            self._reply(200, receipt.as_dict())

    return Handler


def serve(host: str, port: int, live_dir: Path, clock: ServerClock, instrument: str = "XAUUSD") -> None:
    store = LiveStore(Path(live_dir) / "live.sqlite")
    server = ThreadingHTTPServer((host, port), make_handler(store, Path(live_dir), clock, instrument, Limiter()))
    log.info("feed receiver listening on %s:%s (live folder %s)", host, port, live_dir)
    server.serve_forever()
