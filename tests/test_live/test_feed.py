"""Live feed: server-clock to UTC conversion (hand-checked, incl. daylight saving), refusals, duplicates and
conflicts, freshness, agreement with research data, the feed key, and the receiving web service."""

from __future__ import annotations

import json
import sqlite3
import stat
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pandas as pd
import pytest

from marketlab.live import key as fk
from marketlab.live.feed import FeedRejected, LiveStore, agreement, feed_status
from marketlab.live.receiver import MAX_BAD_KEYS_PER_MINUTE, Limiter, make_handler
from marketlab.timeutils import parse_server_timezone

ATHENS = parse_server_timezone("Europe/Athens")       # JustMarkets server clock: UTC+2 winter, UTC+3 summer
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _server_seconds(text: str) -> int:
    """What MT5 sends: the server's wall-clock time counted as if it were UTC."""
    return int(pd.Timestamp(text).value // 10**9)


def _bar(server_time: str, o=2000.0, h=2001.0, l=1999.0, c=2000.5, vol=100, spread=20) -> list:
    return [_server_seconds(server_time), o, h, l, c, vol, spread]


def _message(bars, quote_time="2026-12-24 13:59:58", bid=2000.10, ask=2000.30, **extra) -> dict:
    msg = {"version": 1, "script_version": "1.00", "symbol": "XAUUSD.m", "timeframe": "M15",
           "quote": {"bid": bid, "ask": ask, "server_time": _server_seconds(quote_time)}, "bars": bars}
    msg.update(extra)
    return msg


def _store(tmp_path: Path) -> LiveStore:
    return LiveStore(tmp_path / "live.sqlite")


# --- clock conversion ------------------------------------------------------------------------------------------


def test_winter_and_summer_bars_convert_to_utc_by_hand(tmp_path: Path) -> None:
    store = _store(tmp_path)
    # 23 Dec 2026 20:45 Athens (winter, UTC+2) = 18:45 UTC; 1 Jul 2025 10:00 Athens (summer, UTC+3) = 07:00 UTC.
    receipt = store.accept_message(_message([_bar("2026-12-23 20:45"), _bar("2025-07-01 10:00")]), ATHENS, now=NOW)
    assert receipt.stored == 2 and receipt.refused == []
    times = store.bars(since=pd.Timestamp("2020-01-01", tz="UTC"))["time_utc"].tolist()
    assert times == [pd.Timestamp("2025-07-01 07:00", tz="UTC"), pd.Timestamp("2026-12-23 18:45", tz="UTC")]
    status = feed_status(store, now=NOW)
    assert status.quote_time == pd.Timestamp("2026-12-24 11:59:58", tz="UTC")     # 13:59:58 Athens winter


def test_daylight_saving_ambiguous_hour_is_refused_not_guessed(tmp_path: Path) -> None:
    # Athens clocks go back at 04:00 on 26 Oct 2025, so 03:00-03:59 happens twice: refused, never guessed.
    receipt = _store(tmp_path).accept_message(_message([_bar("2025-10-26 03:15"), _bar("2025-10-26 05:00")]),
                                              ATHENS, now=NOW)
    assert receipt.stored == 1 and "daylight-saving" in receipt.refused[0]


# --- refusals --------------------------------------------------------------------------------------------------


def test_unfinished_bar_is_refused(tmp_path: Path) -> None:
    # Now = 12:00 UTC = 14:00 Athens. The 13:45 bar ends at 14:00: complete. The 14:00 bar has not finished.
    receipt = _store(tmp_path).accept_message(_message([_bar("2026-12-24 13:45"), _bar("2026-12-24 14:00")]),
                                              ATHENS, now=NOW)
    assert receipt.stored == 1 and "not finished" in receipt.refused[0]


@pytest.mark.parametrize("bar, reason", [
    (_bar("2026-12-23 20:40"), "15-minute boundary"),
    (_bar("2026-12-23 20:45", l=2000.8), "prices"),                    # low above the close
    (_bar("2026-12-23 20:45", h=1999.5), "prices"),                    # high below the open
    (_bar("2026-12-23 20:45", o=0.0, l=0.0), "prices"),
    (_bar("2026-12-23 20:45", vol=-1), "negative"),
    ([1, 2, 3], "expected"),
    ([_server_seconds("2026-12-23 20:45"), "2000", 2001, 1999, 2000, 1, 1], "not a number"),
    ([_server_seconds("2026-12-23 20:45"), float("nan"), 2001, 1999, 2000, 1, 1], "not a number"),
])
def test_bad_bars_are_refused_with_a_reason(tmp_path: Path, bar, reason) -> None:
    receipt = _store(tmp_path).accept_message(_message([bar]), ATHENS, now=NOW)
    assert receipt.stored == 0 and reason in receipt.refused[0]


@pytest.mark.parametrize("change, reason", [
    ({"version": 2}, "version"),
    ({"symbol": "EURUSD"}, "is not XAUUSD"),
    ({"timeframe": "H1"}, "timeframe"),
    ({"bars": "nope"}, "list"),
    ({"quote": {"bid": 2000.5, "ask": 2000.1, "server_time": 1}}, "quote refused"),
    ({"quote": {"bid": 2000.1, "ask": 2000.3, "server_time": _server_seconds("2026-12-24 16:00")}}, "future"),
])
def test_bad_messages_are_refused_whole(tmp_path: Path, change, reason) -> None:
    store = _store(tmp_path)
    with pytest.raises(FeedRejected, match=reason):
        store.accept_message({**_message([_bar("2026-12-23 20:45")]), **change}, ATHENS, now=NOW)
    assert store.bars().empty and store.last_receipt() is None


def test_resent_bar_is_a_duplicate_and_a_different_copy_is_a_recorded_conflict(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.accept_message(_message([_bar("2026-12-23 20:45")]), ATHENS, now=NOW)
    again = store.accept_message(_message([_bar("2026-12-23 20:45")]), ATHENS, now=NOW)
    changed = store.accept_message(_message([_bar("2026-12-23 20:45", c=2000.9)]), ATHENS, now=NOW)
    assert (again.duplicates, changed.conflicts) == (1, 1)
    assert store.bars()["close"].tolist() == [2000.5]                  # the first copy is kept
    assert json.loads(store.conflicts()[0]["received"])["close"] == 2000.9
    conn = sqlite3.connect(store.path, isolation_level=None)
    for sql in ("UPDATE bars SET close = 1", "DELETE FROM bars"):
        with pytest.raises(sqlite3.DatabaseError, match="never"):
            conn.execute(sql)
    conn.close()


# --- freshness ---------------------------------------------------------------------------------------------------


def test_status_is_live_only_while_fresh(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert feed_status(store, now=NOW).state == "NO FEED"
    store.accept_message(_message([_bar("2026-12-24 13:30")]), ATHENS, now=NOW)
    live = feed_status(store, now=NOW + pd.Timedelta(seconds=60))
    assert live.state == "LIVE" and live.usable and live.bid == 2000.10 and live.broker_symbol == "XAUUSD.m"
    assert live.last_bar == pd.Timestamp("2026-12-24 11:30", tz="UTC")
    stale = feed_status(store, now=NOW + pd.Timedelta(seconds=61))
    assert stale.state == "STALE" and not stale.usable and "61 s ago" in stale.message


# --- agreement with research data ----------------------------------------------------------------------------------


def test_agreement_counts_bars_within_half_a_tick() -> None:
    t = pd.date_range("2026-12-23 17:00", periods=4, freq="15min", tz="UTC")
    data = pd.DataFrame({"time_utc": t, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5})
    live = data.iloc[1:].copy()
    live = pd.concat([live, pd.DataFrame({"time_utc": [t[-1] + pd.Timedelta(minutes=15)], "open": [1.0],
                                          "high": [2.0], "low": [0.5], "close": [1.5]})], ignore_index=True)
    live.loc[live.index[0], "close"] = 1.504          # within half a tick (0.005)
    live.loc[live.index[1], "high"] = 2.01             # one full tick off
    result = agreement(live, data)
    assert (result["overlap"], result["agree"], result["live_bars"]) == (3, 2, 4)
    assert result["max_difference"] == pytest.approx(0.01)
    assert agreement(live.iloc[3:], data)["overlap"] == 0


def _shared(n: int = 4) -> tuple[pd.DataFrame, pd.DataFrame]:
    t = pd.date_range("2026-12-23 17:00", periods=n, freq="15min", tz="UTC")
    data = pd.DataFrame({"time_utc": t, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5})
    return data.copy(), data


def test_research_files_unfinished_last_bar_is_set_apart_and_reported() -> None:
    live, data = _shared()
    # The real case: exported while forming - same open, narrower range, different close.
    data.loc[3, ["high", "low", "close"]] = [100.8, 99.5, 100.2]
    result = agreement(live, data)
    assert result["verdict"] == "PASS"
    assert (result["overlap"], result["compared"], result["agree"]) == (4, 3, 3)
    assert result["unfinished_last"]["close_data"] == 100.2 and result["unfinished_last"]["close_live"] == 100.5
    assert result["max_difference"] == 0.0                     # the set-apart bar is not in the headline numbers


@pytest.mark.parametrize("change", [
    {"open": 100.1},                       # a different open is not a forming candle
    {"high": 101.2},                       # the research range is WIDER than the finished bar
    {"low": 98.7},
])
def test_last_bar_that_is_not_an_unfinished_candle_still_fails(change: dict) -> None:
    live, data = _shared()
    for k, v in change.items():
        data.loc[3, k] = v
    result = agreement(live, data)
    assert result["verdict"] == "FAIL" and result["unfinished_last"] is None and result["compared"] == 4


def test_only_the_research_files_last_bar_can_be_set_apart() -> None:
    live, data = _shared()
    data.loc[2, ["high", "close"]] = [100.8, 100.2]           # same shape, but not the file's last bar
    result = agreement(live, data)
    assert result["verdict"] == "FAIL" and result["unfinished_last"] is None
    data.loc[3, ["high", "close"]] = [100.8, 100.2]           # an unfinished last bar does not excuse bar 2
    result = agreement(live, data)
    assert result["verdict"] == "FAIL" and result["unfinished_last"] is not None and result["agree"] == 2


def test_last_live_bar_beyond_the_file_is_not_mistaken_for_the_files_last_bar() -> None:
    live, data = _shared()
    data = data.iloc[:3].copy()                                # file ends one bar earlier than the live feed
    live.loc[2, ["high", "close"]] = [101.2, 100.9]            # the finished live bar grew past the file's last bar
    result = agreement(live, data)
    assert result["unfinished_last"] is not None and result["verdict"] == "PASS"
    data.loc[1, "close"] = 100.3
    assert agreement(live, data)["verdict"] == "FAIL"


# --- feed key --------------------------------------------------------------------------------------------------------


def test_key_is_stored_only_as_a_hash_and_replacing_it_disables_the_old_one(tmp_path: Path) -> None:
    first = fk.create_key(tmp_path)
    text = (tmp_path / fk.KEY_FILE).read_text()
    assert first not in text and len(first) >= 40
    assert stat.S_IMODE((tmp_path / fk.KEY_FILE).stat().st_mode) == 0o600
    assert fk.check_key(tmp_path, first) and not fk.check_key(tmp_path, first + "x") and not fk.check_key(tmp_path, "")
    second = fk.create_key(tmp_path)
    assert fk.check_key(tmp_path, second) and not fk.check_key(tmp_path, first)
    assert set(fk.key_info(tmp_path)) == {"created_at"}
    assert fk.key_info(tmp_path / "none") is None and not fk.check_key(tmp_path / "none", second)


# --- the receiving service ---------------------------------------------------------------------------------------------


@pytest.fixture
def service(tmp_path: Path):
    key = fk.create_key(tmp_path)
    store = _store(tmp_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, tmp_path, ATHENS, "XAUUSD", Limiter()))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", key, store
    server.shutdown()


def _post(url: str, body: bytes, key: str | None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json", **({"X-MarketLab-Key": key} if key else {})}
    request = urllib.request.Request(url + "/feed/v1/bars", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_service_accepts_a_keyed_message_like_the_mt5_script_sends(service) -> None:
    url, key, store = service
    # Built the way MarketLabFeed.mq5 builds it: numbers written with the symbol's 2 digits, no spaces.
    body = ('{"version":1,"script_version":"1.00","symbol":"XAUUSD.m","timeframe":"M15","quote":{"bid":2000.10,'
            f'"ask":2000.30,"server_time":{_server_seconds("2026-12-23 20:59:58")}}},"bars":[[{_server_seconds("2026-12-23 20:30")},'
            '2000.00,2001.00,1999.00,2000.50,100,20],[' + str(_server_seconds("2026-12-23 20:45")) +
            ',2000.50,2002.00,2000.10,2001.20,90,22]]}').encode()
    status, reply = _post(url, body, key)
    assert status == 200 and reply["stored"] == 2 and reply["refused"] == 0
    assert store.bars()["time_utc"].iloc[-1] == pd.Timestamp("2026-12-23 18:45", tz="UTC")


def test_service_refuses_wrong_keys_bad_bodies_and_locks_out_guessing(service) -> None:
    url, key, store = service
    good = json.dumps(_message([_bar("2026-12-23 20:45")], quote_time="2026-12-23 20:59:00")).encode()
    assert _post(url, good, None)[0] == 401
    assert _post(url, b"{not json", key)[0] == 400
    assert _post(url, json.dumps({"version": 9}).encode(), key)[0] == 422
    import http.client
    conn = http.client.HTTPConnection(url.split("//")[1], timeout=5)       # announces 600 KB, refused unread
    conn.putrequest("POST", "/feed/v1/bars")
    for name, value in (("X-MarketLab-Key", key), ("Content-Length", str(600 * 1024))):
        conn.putheader(name, value)
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()
    with urllib.request.urlopen(url + "/feed/v1/health", timeout=5) as r:
        assert json.loads(r.read()) == {"ok": True}
    with pytest.raises(urllib.error.HTTPError) as missing:
        urllib.request.urlopen(url + "/anything", timeout=5)
    assert missing.value.code == 404
    for _ in range(MAX_BAD_KEYS_PER_MINUTE):
        _post(url, good, "guess")
    assert _post(url, good, key)[0] == 429                                # locked out, even with the right key
    assert store.bars().empty


def test_limiter_caps_requests_and_expires_the_lockout() -> None:
    limiter = Limiter()
    for i in range(MAX_BAD_KEYS_PER_MINUTE):
        limiter.bad_key(now=100.0 + i)
    assert not limiter.allow(now=110.0) and limiter.allow(now=171.0)
    fresh = Limiter()
    assert all(fresh.allow(now=0.0) for _ in range(120)) and not fresh.allow(now=0.0)
    assert fresh.allow(now=61.0)


# --- terminal name and economic calendar (script 1.10) ---------------------------------------------------------------


def _event(value_id=101, time="2026-12-24 15:30", actual=None, forecast=165.0, previous=150.0, **extra) -> dict:
    ev = {"id": value_id, "event": 840030016, "time": _server_seconds(time), "mode": "CALENDAR_TIMEMODE_DATETIME",
          "importance": "CALENDAR_IMPORTANCE_HIGH", "currency": "USD", "name": "Nonfarm Payrolls",
          "actual": actual, "forecast": forecast, "previous": previous, "revision": 0}
    ev.update(extra)
    return ev


def test_calendar_event_is_stored_in_utc(tmp_path: Path) -> None:
    store = _store(tmp_path)
    receipt = store.accept_message(_message([], calendar=[_event()], source="mac"), ATHENS, now=NOW)
    assert receipt.calendar_stored == 1 and not receipt.refused
    cal = store.calendar()
    assert len(cal) == 1
    row = cal.iloc[0]
    # 15:30 on the Athens server clock in December (UTC+2) = 13:30 UTC.
    assert row["time_utc"] == pd.Timestamp("2026-12-24 13:30", tz="UTC")
    assert (row["importance"], row["time_mode"], row["currency"]) == ("high", "exact", "USD")
    assert pd.isna(row["actual"]) and row["forecast"] == 165.0 and row["source"] == "mac"
    assert store.calendar_delivered_at() == pd.Timestamp(NOW)


def test_an_unchanged_event_is_stored_once_and_a_revision_is_a_new_version(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for k in range(3):                                                  # the same version, sent again later
        store.accept_message(_message([], calendar=[_event()]), ATHENS, now=NOW + pd.Timedelta(minutes=10 * k))
    assert store.calendar().iloc[0]["received_at"] == pd.Timestamp(NOW)   # first arrival kept, never replaced
    later = NOW + pd.Timedelta(hours=2)
    receipt = store.accept_message(_message([], calendar=[_event(actual=210.0)]), ATHENS, now=later)
    assert receipt.calendar_stored == 1
    with sqlite3.connect(tmp_path / "live.sqlite") as conn:
        assert conn.execute("SELECT COUNT(*) FROM calendar_values").fetchone()[0] == 2
    latest = store.calendar().iloc[0]
    assert latest["actual"] == 210.0 and latest["received_at"] == pd.Timestamp(later)


def test_stored_calendar_versions_can_not_be_changed_or_deleted(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.accept_message(_message([], calendar=[_event()]), ATHENS, now=NOW)
    with sqlite3.connect(tmp_path / "live.sqlite") as conn:
        with pytest.raises(sqlite3.IntegrityError, match="never changed"):
            conn.execute("UPDATE calendar_values SET actual = 1")
        with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
            conn.execute("DELETE FROM calendar_values")


@pytest.mark.parametrize("bad,reason", [
    ({"importance": "VERY_HIGH"}, "importance"), ({"mode": "SOMETIME"}, "time mode"), ({"currency": "usd"}, "currency"),
    ({"name": ""}, "name"), ({"actual": "210K"}, "actual"), ({"id": 0}, "positive"), ({"event": None}, "event"), ({"revision": -1}, "positive")])
def test_a_bad_calendar_event_is_refused_alone(tmp_path: Path, bad, reason) -> None:
    store = _store(tmp_path)
    receipt = store.accept_message(_message([_bar("2026-12-24 13:30")], calendar=[_event(**bad), _event(102)]),
                                   ATHENS, now=NOW)
    assert receipt.stored == 1 and receipt.calendar_stored == 1          # the bar and the good event are kept
    assert len(receipt.refused) == 1 and reason in receipt.refused[0] and "calendar event 0" in receipt.refused[0]


def test_an_oversized_calendar_is_refused_but_prices_are_kept(tmp_path: Path) -> None:
    store = _store(tmp_path)
    receipt = store.accept_message(_message([_bar("2026-12-24 13:30")], calendar=[_event(i + 1) for i in range(501)]),
                                   ATHENS, now=NOW)
    assert receipt.stored == 1 and receipt.calendar_stored == 0 and "at most 500" in receipt.refused[0]


@pytest.mark.parametrize("source", ["Mac", "my mac", "x" * 21, 5])
def test_a_bad_terminal_name_refuses_the_message(tmp_path: Path, source) -> None:
    with pytest.raises(FeedRejected, match="source"):
        _store(tmp_path).accept_message(_message([], source=source), ATHENS, now=NOW)


def test_two_terminals_feed_together(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.accept_message(_message([_bar("2026-12-24 13:30")], source="mac"), ATHENS, now=NOW)
    receipt = store.accept_message(_message([_bar("2026-12-24 13:30")], source="server"), ATHENS,
                                   now=NOW + pd.Timedelta(seconds=2))
    assert receipt.duplicates == 1 and receipt.conflicts == 0           # the same broker bar from both
    sources = store.sources(pd.Timestamp(NOW) - pd.Timedelta(minutes=1))
    assert list(sources["source"]) == ["server", "mac"] and list(sources["messages"]) == [1, 1]
    assert store.calendar_delivered_at() is None                       # neither sent a calendar


def test_an_old_database_gets_the_new_receipt_columns(tmp_path: Path) -> None:
    path = tmp_path / "live.sqlite"
    with sqlite3.connect(path) as conn:                                 # receipts as script 1.00 databases have it
        conn.execute("CREATE TABLE receipts (receipt_id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL, "
                     "symbol TEXT NOT NULL, broker_symbol TEXT NOT NULL, quote_time_utc TEXT, bid REAL, ask REAL, "
                     "bars_sent INTEGER NOT NULL, bars_stored INTEGER NOT NULL, bars_refused INTEGER NOT NULL, "
                     "script_version TEXT NOT NULL DEFAULT '')")
        conn.execute("INSERT INTO receipts (received_at, symbol, broker_symbol, bars_sent, bars_stored, bars_refused) "
                     "VALUES ('2026-12-24T11:00:00Z', 'XAUUSD', 'XAUUSD.m', 0, 0, 0)")
    store = LiveStore(path)
    store.accept_message(_message([], source="mac"), ATHENS, now=NOW)
    assert list(store.sources(pd.Timestamp("2026-12-24", tz="UTC"))["source"]) == ["mac", ""]
