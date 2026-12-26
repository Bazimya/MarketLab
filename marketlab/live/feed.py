"""Live market data from the owner's MT5 terminal: check it, convert it to UTC, store it, say how fresh it is.

What this file does
-------------------
The MarketLab feed script running in MT5 (deploy/mt5/MarketLabFeed.mq5) sends, every few seconds, one
message with the current bid/ask and the latest COMPLETED M15 bars, all in the broker's server clock.
`accept_message()` checks every field, converts bar times to UTC with the configured broker timezone
(config/sessions.yaml, the same conversion the importer uses), and stores the result in a separate live
database (live/live.sqlite), so the research records are never touched.

Rules, all enforced here and tested:
  - nothing is invented: a bar is stored exactly as received, or refused with a reason;
  - only completed bars are stored (a bar whose end is still in the future is refused);
  - a stored bar is never overwritten: a later, different copy is kept as a recorded conflict;
  - live data always carries its receive time; `feed_status()` calls it LIVE only while fresh, and
    anything that uses it (later stages) must stop when it is STALE.

`agreement()` compares stored live bars with an imported dataset on the times both have: the check that
the live feed, its clock conversion and the research data describe the same prices.
"""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import pandas as pd

from marketlab.timeutils import ServerClock, server_to_utc

PROTOCOL_VERSION = 1
TIMEFRAME = "M15"
BAR_SECONDS = 15 * 60
MAX_BARS_PER_MESSAGE = 2000
MAX_MESSAGE_BYTES = 512 * 1024
DEFAULT_LIVE_DIR = Path(__file__).resolve().parents[2] / "live"
FRESH_SECONDS = 60            # LIVE while the last message is at most this old (the script sends every 5 s)
FUTURE_TOLERANCE = timedelta(minutes=2)   # clock difference allowed between the Mac and the server
PRICE_TOLERANCE = 1e-9

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    symbol           TEXT NOT NULL,
    timeframe        TEXT NOT NULL,
    time_utc         TEXT NOT NULL,
    time_server      TEXT NOT NULL,
    open             REAL NOT NULL,
    high             REAL NOT NULL,
    low              REAL NOT NULL,
    close            REAL NOT NULL,
    tick_volume      INTEGER,
    spread_points    INTEGER,
    broker_symbol    TEXT NOT NULL,
    received_at      TEXT NOT NULL,
    PRIMARY KEY (symbol, timeframe, time_utc)
);
CREATE TABLE IF NOT EXISTS bar_conflicts (
    conflict_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol         TEXT NOT NULL,
    timeframe      TEXT NOT NULL,
    time_utc       TEXT NOT NULL,
    stored         TEXT NOT NULL,
    received       TEXT NOT NULL,
    received_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
    receipt_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at    TEXT NOT NULL,
    symbol         TEXT NOT NULL,
    broker_symbol  TEXT NOT NULL,
    quote_time_utc TEXT,
    bid            REAL,
    ask            REAL,
    bars_sent      INTEGER NOT NULL,
    bars_stored    INTEGER NOT NULL,
    bars_refused   INTEGER NOT NULL,
    script_version TEXT NOT NULL DEFAULT ''
);
CREATE TRIGGER IF NOT EXISTS bars_never_change BEFORE UPDATE ON bars
BEGIN SELECT RAISE(ABORT, 'a stored live bar is never changed; a different copy is recorded as a conflict'); END;
CREATE TRIGGER IF NOT EXISTS bars_never_deleted BEFORE DELETE ON bars
BEGIN SELECT RAISE(ABORT, 'live bars are never deleted'); END;
"""


class FeedRejected(ValueError):
    """The whole message was refused (bad format, wrong symbol, wrong timeframe...)."""


@dataclass
class Receipt:
    stored: int = 0
    duplicates: int = 0
    conflicts: int = 0
    refused: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"stored": self.stored, "duplicates": self.duplicates, "conflicts": self.conflicts,
                "refused": len(self.refused), "reasons": self.refused[:10]}


def _iso(t: datetime | pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} is not a number")
    return float(value)


def _server_seconds_to_utc(seconds: int, clock: ServerClock) -> Optional[pd.Timestamp]:
    """MT5 times count seconds as if the server's wall clock were UTC. None when that clock time is ambiguous
    or does not exist (a daylight-saving change), exactly as the importer treats such rows."""
    naive = pd.Series([pd.Timestamp(seconds, unit="s")])
    utc, ambiguous, nonexistent = server_to_utc(naive, clock)
    if bool(ambiguous.iloc[0]) or bool(nonexistent.iloc[0]):
        return None
    return utc.iloc[0]


class LiveStore:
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
            with conn:
                yield conn
        finally:
            conn.close()

    # -- writing ---------------------------------------------------------------------------------------

    def accept_message(self, message: Any, clock: ServerClock, instrument: str = "XAUUSD",
                       now: Optional[datetime] = None) -> Receipt:
        now = now or datetime.now(timezone.utc)
        if not isinstance(message, dict):
            raise FeedRejected("the message is not a JSON object")
        if message.get("version") != PROTOCOL_VERSION:
            raise FeedRejected(f"unsupported message version {message.get('version')!r}; expected {PROTOCOL_VERSION}")
        broker_symbol = str(message.get("symbol", ""))
        if not broker_symbol.upper().startswith(instrument.upper()) or len(broker_symbol) > 32:
            raise FeedRejected(f"symbol {broker_symbol!r} is not {instrument}; attach the script to a {instrument} chart")
        if message.get("timeframe") != TIMEFRAME:
            raise FeedRejected(f"timeframe {message.get('timeframe')!r}; the script must send {TIMEFRAME} bars")
        bars = message.get("bars")
        if not isinstance(bars, list) or len(bars) > MAX_BARS_PER_MESSAGE:
            raise FeedRejected(f"bars must be a list of at most {MAX_BARS_PER_MESSAGE}")

        quote_time, bid, ask = None, None, None
        quote = message.get("quote")
        if quote is not None:
            try:
                bid, ask = _number(quote.get("bid"), "bid"), _number(quote.get("ask"), "ask")
                seconds = int(_number(quote.get("server_time"), "server_time"))
                if bid <= 0 or ask < bid:
                    raise ValueError("bid/ask are not a valid quote (bid > 0, ask >= bid)")
                quote_time = _server_seconds_to_utc(seconds, clock)
                if quote_time is not None and quote_time > pd.Timestamp(now) + FUTURE_TOLERANCE:
                    raise ValueError("the quote's time is in the future: check the broker timezone setting")
            except (ValueError, AttributeError, TypeError) as exc:
                raise FeedRejected(f"quote refused: {exc}") from exc

        receipt = Receipt()
        rows = []
        for i, bar in enumerate(bars):
            try:
                if not isinstance(bar, list) or len(bar) != 7:
                    raise ValueError("expected [time, open, high, low, close, tick_volume, spread]")
                seconds = int(_number(bar[0], "time"))
                o, h, l, c = (_number(bar[k], n) for k, n in ((1, "open"), (2, "high"), (3, "low"), (4, "close")))
                volume, spread = int(_number(bar[5], "tick_volume")), int(_number(bar[6], "spread"))
                if seconds % BAR_SECONDS:
                    raise ValueError("time is not on a 15-minute boundary")
                if min(o, h, l, c) <= 0 or l > min(o, c) or h < max(o, c) or l > h:
                    raise ValueError("prices break high >= open, close >= low > 0")
                if volume < 0 or spread < 0:
                    raise ValueError("negative tick volume or spread")
                start = _server_seconds_to_utc(seconds, clock)
                if start is None:
                    raise ValueError("server time falls in a daylight-saving change (ambiguous or missing)")
                if start + pd.Timedelta(seconds=BAR_SECONDS) > pd.Timestamp(now) + FUTURE_TOLERANCE:
                    raise ValueError("the bar has not finished yet (or the broker timezone setting is wrong)")
            except (ValueError, TypeError, OverflowError) as exc:
                receipt.refused.append(f"bar {i}: {exc}")
                continue
            rows.append((instrument, TIMEFRAME, _iso(start), pd.Timestamp(seconds, unit="s").isoformat(),
                         o, h, l, c, volume, spread, broker_symbol, _iso(now)))

        with self._connect() as conn:
            for row in rows:
                existing = conn.execute("SELECT open, high, low, close FROM bars WHERE symbol=? AND timeframe=? "
                                        "AND time_utc=?", row[:3]).fetchone()
                if existing is None:
                    conn.execute("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row)
                    receipt.stored += 1
                elif all(abs(existing[k] - row[4 + n]) <= PRICE_TOLERANCE
                         for n, k in enumerate(("open", "high", "low", "close"))):
                    receipt.duplicates += 1
                else:
                    conn.execute("INSERT INTO bar_conflicts (symbol, timeframe, time_utc, stored, received, received_at)"
                                 " VALUES (?,?,?,?,?,?)",
                                 (*row[:3], json.dumps(dict(existing)),
                                  json.dumps({"open": row[4], "high": row[5], "low": row[6], "close": row[7]}),
                                  row[11]))
                    receipt.conflicts += 1
            conn.execute("INSERT INTO receipts (received_at, symbol, broker_symbol, quote_time_utc, bid, ask, "
                         "bars_sent, bars_stored, bars_refused, script_version) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (_iso(now), instrument, broker_symbol, _iso(quote_time) if quote_time is not None else None,
                          bid, ask, len(bars), receipt.stored, len(receipt.refused),
                          str(message.get("script_version", ""))[:32]))
        return receipt

    # -- reading ---------------------------------------------------------------------------------------

    def bars(self, instrument: str = "XAUUSD", since: Optional[pd.Timestamp] = None) -> pd.DataFrame:
        sql = "SELECT * FROM bars WHERE symbol=? AND timeframe=?"
        args: list[Any] = [instrument, TIMEFRAME]
        if since is not None:
            sql += " AND time_utc >= ?"
            args.append(_iso(since))
        with self._connect() as conn:
            frame = pd.read_sql_query(sql + " ORDER BY time_utc", conn, params=args)
        frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True)
        return frame

    def last_receipt(self, instrument: str = "XAUUSD") -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM receipts WHERE symbol=? ORDER BY receipt_id DESC LIMIT 1",
                               (instrument,)).fetchone()
        return dict(row) if row else None

    def price_changed_at(self, instrument: str = "XAUUSD") -> Optional[pd.Timestamp]:
        """When the bid or ask last changed: the arrival of the first message carrying the current quote, after one
        that carried a different quote. None if no change has been seen. (The script's `server_time` is the broker's
        clock at sending, not the time of the last price, so it can't show this.)"""
        with self._connect() as conn:
            last = conn.execute("SELECT receipt_id, bid, ask FROM receipts WHERE symbol=? AND bid IS NOT NULL "
                                "ORDER BY receipt_id DESC LIMIT 1", (instrument,)).fetchone()
            if last is None:
                return None
            other = conn.execute("SELECT receipt_id FROM receipts WHERE symbol=? AND bid IS NOT NULL AND "
                                 "(bid != ? OR ask != ?) ORDER BY receipt_id DESC LIMIT 1",
                                 (instrument, last["bid"], last["ask"])).fetchone()
            if other is None:
                return None
            first = conn.execute("SELECT received_at FROM receipts WHERE symbol=? AND bid IS NOT NULL AND "
                                 "receipt_id > ? ORDER BY receipt_id LIMIT 1",
                                 (instrument, other["receipt_id"])).fetchone()
        return pd.Timestamp(first["received_at"])

    def conflicts(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM bar_conflicts ORDER BY conflict_id")]


# --- freshness ---------------------------------------------------------------------------------------------


@dataclass
class FeedStatus:
    state: str                      # "LIVE", "STALE" or "NO FEED"
    message: str
    last_received: Optional[pd.Timestamp] = None
    age_seconds: Optional[float] = None
    quote_time: Optional[pd.Timestamp] = None
    bid: Optional[float] = None
    ask: Optional[float] = None
    last_bar: Optional[pd.Timestamp] = None
    broker_symbol: str = ""

    @property
    def usable(self) -> bool:
        """Only fresh data may be used for anything live (later stages check this)."""
        return self.state == "LIVE"


def feed_status(store: LiveStore, instrument: str = "XAUUSD", now: Optional[datetime] = None,
                fresh_seconds: int = FRESH_SECONDS) -> FeedStatus:
    now_ts = pd.Timestamp(now or datetime.now(timezone.utc))
    receipt = store.last_receipt(instrument)
    if receipt is None:
        return FeedStatus("NO FEED", "No data has arrived from MT5 yet.")
    received = pd.Timestamp(receipt["received_at"])
    age = (now_ts - received).total_seconds()
    bars = store.bars(instrument, since=now_ts - pd.Timedelta(days=7))
    last_bar = bars["time_utc"].iloc[-1] if not bars.empty else None
    common = dict(last_received=received, age_seconds=age,
                  quote_time=pd.Timestamp(receipt["quote_time_utc"]) if receipt["quote_time_utc"] else None,
                  bid=receipt["bid"], ask=receipt["ask"], last_bar=last_bar, broker_symbol=receipt["broker_symbol"])
    if age > fresh_seconds:
        return FeedStatus("STALE", f"The last update arrived {_ago(age)} ago. Live use is paused until MT5 sends "
                                   "again (is the Mac awake, MT5 open and the script running? Is the market open?).",
                          **common)
    return FeedStatus("LIVE", f"Updated {_ago(age)} ago.", **common)


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    if seconds < 172800:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} days"


# --- agreement with imported research data ---------------------------------------------------------------------


def agreement(live: pd.DataFrame, research: pd.DataFrame, tick_size: float = 0.01) -> dict[str, Any]:
    """Compare live bars with dataset bars at the same UTC times. Prices agree when within half a tick.

    One case is set apart instead of counted as a disagreement: the dataset's own LAST bar, when it looks like a
    candle that was still forming when the file was exported from MT5 - the same open, and a high-low range inside
    the finished live bar's range (a candle only ever widens as it forms; only its close can move both ways). It is
    reported as `unfinished_last`, never hidden, and any other mismatch still fails the check. The verdict is PASS
    only when every other shared bar agrees.
    """
    merged = live[["time_utc", "open", "high", "low", "close"]].merge(
        research[["time_utc", "open", "high", "low", "close"]], on="time_utc", suffixes=("_live", "_data"))
    result: dict[str, Any] = {"overlap": int(len(merged)), "live_bars": int(len(live)), "unfinished_last": None}
    if merged.empty:
        result.update({"agree": 0, "compared": 0, "share": None, "max_difference": None, "first": None,
                       "last": None, "verdict": None})
        return result
    diffs = pd.concat([(merged[f"{k}_live"] - merged[f"{k}_data"]).abs() for k in ("open", "high", "low", "close")],
                      axis=1).max(axis=1)
    half = tick_size / 2 + PRICE_TOLERANCE
    agree = diffs <= half
    compared = pd.Series(True, index=merged.index)
    last = merged.index[merged["time_utc"] == research["time_utc"].max()]
    if len(last) and not agree[last[0]]:
        row = merged.loc[last[0]]
        if (abs(row["open_live"] - row["open_data"]) <= half and row["high_data"] <= row["high_live"] + half
                and row["low_data"] >= row["low_live"] - half):
            compared[last[0]] = False
            result["unfinished_last"] = row.to_dict()
    checked = agree[compared]
    result.update({"agree": int(checked.sum()), "compared": int(compared.sum()),
                   "share": float(checked.mean()) if len(checked) else None,
                   "max_difference": float(diffs[compared].max()) if len(checked) else None,
                   "first": merged["time_utc"].min(), "last": merged["time_utc"].max(),
                   "verdict": "PASS" if bool(checked.all()) else "FAIL",
                   "examples": merged[compared & ~agree].head(5).to_dict("records")})
    return result
