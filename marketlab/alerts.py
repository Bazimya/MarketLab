"""Phone alerts through ntfy (PRODUCT_VISION.md section 12: "notify me when a meaningful event requires attention").

What this file does
-------------------
1. The alert channel is an ntfy topic: a random name such as `marketlab-<22 random characters>`. Anyone who knows the
   name can read its messages, so it is made long and unguessable, created on the Settings page, shown only there
   (behind the dashboard password), and kept in `<live dir>/alert_channel.json`, readable by the MarketLab user only.
   The owner subscribes to it in the free ntfy app. Replacing it makes the old name useless.
2. `run()` (the `alerts-check` command, started by marketlab-alerts.timer) works out what needs the owner exactly as
   the home page does (marketlab/ui/home.py) and sends one alert for each blocked or action item that is new:
     - an item is "active" from the moment its alert was sent until it no longer appears; then it is "cleared";
     - the same problem therefore alerts once, and alerts again only if it clears and later comes back;
     - a failed send is recorded and retried at the next check; at most MAX_PER_RUN alerts are sent per check.
   Notes ("info") are never sent. Every send, failure and clearing is kept in the append-only `alerts` table.
3. What a message contains: a fixed short sentence per kind of item (home.Item.alert), never a price, balance,
   lot size, stop, strategy result or account detail, plus a link to the dashboard (which needs the password).

This is the only background job with network access, and it only posts these messages: it places no orders and
reads nothing from the broker.
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import pandas as pd

CHANNEL_FILE = "alert_channel.json"
DEFAULT_SERVER = "https://ntfy.sh"
MAX_PER_RUN = 5
LEVELS = ("blocked", "warning")
TITLES = {"blocked": "MarketLab: something is blocked", "warning": "MarketLab: action needed"}
PRIORITY = {"blocked": "high", "warning": "default"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    alert_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    key       TEXT NOT NULL,
    event     TEXT NOT NULL CHECK (event IN ('sent', 'failed', 'cleared')),
    level     TEXT NOT NULL,
    text      TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT ''
);
CREATE TRIGGER IF NOT EXISTS alerts_no_update BEFORE UPDATE ON alerts
BEGIN SELECT RAISE(ABORT, 'the alert log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS alerts_no_delete BEFORE DELETE ON alerts
BEGIN SELECT RAISE(ABORT, 'the alert log is append-only'); END;
"""


# --- the channel ------------------------------------------------------------------------------------------------------


def channel_info(live_dir: Path) -> Optional[dict[str, str]]:
    path = Path(live_dir) / CHANNEL_FILE
    if not path.exists():
        return None
    return json.loads(path.read_text())


def create_channel(live_dir: Path, now: Optional[pd.Timestamp] = None, server: str = DEFAULT_SERVER) -> dict[str, str]:
    """A new random topic; replaces any earlier one. The file is readable by its owner only."""
    live_dir = Path(live_dir)
    live_dir.mkdir(parents=True, exist_ok=True)
    topic = "marketlab-" + secrets.token_urlsafe(16).replace("_", "x").replace("-", "y")
    info = {"topic": topic, "server": server.rstrip("/"),
            "created_at": (now or pd.Timestamp.now(tz="UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")}
    path = live_dir / CHANNEL_FILE
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(info, fh)
    os.replace(tmp, path)
    return info


Sender = Callable[[dict[str, str], str, str, str], None]


def send(channel: dict[str, str], title: str, message: str, priority: str) -> None:
    """Post one message to the channel's ntfy topic. Raises on any failure."""
    headers = {"Title": title, "Priority": priority, "Tags": "chart_with_upwards_trend"}
    url = os.environ.get("MARKETLAB_PUBLIC_URL")
    if url:
        headers["Click"] = url
    request = urllib.request.Request(f"{channel['server']}/{channel['topic']}", data=message.encode("utf-8"),
                                     headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:      # noqa: S310 (https URL from our own file)
        if not 200 <= response.status < 300:
            raise OSError(f"ntfy answered {response.status}")


def send_test(live_dir: Path, sender: Sender = send) -> None:
    channel = channel_info(live_dir)
    if channel is None:
        raise ValueError("No alert channel yet: create one first.")
    sender(channel, "MarketLab: test alert", "Alerts from MarketLab reach this phone.", "default")


# --- the log ----------------------------------------------------------------------------------------------------------


class AlertLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def record(self, now: pd.Timestamp, key: str, event: str, level: str, text: str, detail: str = "") -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO alerts (at, key, event, level, text, detail) VALUES (?,?,?,?,?,?)",
                         (pd.Timestamp(now).strftime("%Y-%m-%dT%H:%M:%SZ"), key, event, level, text, detail))

    def active(self) -> dict[str, str]:
        """Keys whose latest sent/cleared event is 'sent' (failures don't count), with their level."""
        with self._connect() as conn:
            rows = conn.execute("SELECT key, event, level FROM alerts WHERE event IN ('sent', 'cleared') "
                                "ORDER BY alert_id").fetchall()
        state: dict[str, tuple[str, str]] = {}
        for r in rows:
            state[r["key"]] = (r["event"], r["level"])
        return {k: lvl for k, (ev, lvl) in state.items() if ev == "sent"}

    def entries(self, limit: int = 50) -> pd.DataFrame:
        with self._connect() as conn:
            frame = pd.read_sql_query("SELECT * FROM alerts ORDER BY alert_id DESC LIMIT ?", conn, params=[limit])
        frame["at"] = pd.to_datetime(frame["at"], utc=True)
        return frame


# --- one check ----------------------------------------------------------------------------------------------------------


def dispatch(items: list[Any], log: AlertLog, channel: dict[str, str], now: pd.Timestamp,
             sender: Sender = send) -> dict[str, int]:
    """Send the new items, record cleared ones. `items` are home.Item, most urgent first."""
    wanted = [i for i in items if i.level in LEVELS and i.key and i.alert]
    active = log.active()
    current = {i.key for i in wanted}
    counts = {"sent": 0, "failed": 0, "cleared": 0, "still_active": 0}
    for key, level in active.items():
        if key not in current:
            log.record(now, key, "cleared", level, "no longer needs attention")
            counts["cleared"] += 1
    for item in wanted:
        if item.key in active:
            counts["still_active"] += 1
            continue
        if counts["sent"] + counts["failed"] >= MAX_PER_RUN:
            break
        try:
            sender(channel, TITLES[item.level], item.alert, PRIORITY[item.level])
        except Exception as exc:                      # recorded, retried at the next check
            log.record(now, item.key, "failed", item.level, item.alert, type(exc).__name__)
            counts["failed"] += 1
        else:
            log.record(now, item.key, "sent", item.level, item.alert)
            counts["sent"] += 1
    return counts


def current_items(paths, now: pd.Timestamp) -> list[Any]:
    """What needs the owner now, worked out exactly as the home page does."""
    from marketlab.live import intelligence as it
    from marketlab.live import scanner
    from marketlab.live.feed import LiveStore
    from marketlab.live.opportunities import LOG_FILE
    from marketlab.research.datasets import load_research_dataset
    from marketlab.ui import home

    live = paths.live_dir / LOG_FILE
    store = LiveStore(live) if live.exists() else None
    status = None
    if store is not None:
        row = scanner.latest_dataset(paths)
        bars = (load_research_dataset(row["dataset_id"], paths.data_root).bars[["time_utc", "open", "high", "low",
                                                                              "close"]]
                if row is not None else pd.DataFrame(columns=["time_utc", "open", "high", "low", "close"]))
        status = it.current_status(store, it.market_hours(bars), now)
    research, _ = home.research_overview(paths)
    try:
        standings = scanner.standings(paths)
    except Exception:
        standings = {}
    return home.attention(home.gather(paths, now, store, status, research, standings))


def run(paths, now: Optional[pd.Timestamp] = None, sender: Sender = send) -> str:
    now = now or pd.Timestamp.now(tz="UTC")
    channel = channel_info(paths.live_dir)
    if channel is None:
        return "no alert channel yet: create one on the Settings page"
    from marketlab.live.opportunities import LOG_FILE

    counts = dispatch(current_items(paths, now), AlertLog(paths.live_dir / LOG_FILE), channel, now, sender)
    return (f"{now:%Y-%m-%d %H:%M:%S} UTC: {counts['sent']} alert(s) sent, {counts['failed']} failed, "
            f"{counts['cleared']} cleared, {counts['still_active']} still active")
