"""Manual trade journal: server-time conversion, refusals, append-only versions with reasons, ticket links, and the
per-trade review (hand-calculated). Contract: 0.01 = 1 USD per lot, lots 0.01 to 100 in steps of 0.01."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from marketlab.instruments.model import InstrumentModel
from marketlab.live import journal as j
from marketlab.live import preparation as prep
from marketlab.timeutils import parse_server_timezone

GOLD = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 100.0, 0.01, "USD", "test")
ATHENS = parse_server_timezone("Europe/Athens")
OPENED = pd.Timestamp("2026-12-28 08:02", tz="UTC")
NOW = pd.Timestamp("2026-12-28 18:00", tz="UTC")


def _open(**kw) -> j.OpenRecord:
    base = dict(direction="long", opened_at=OPENED, entry_price=2000.31, lots=0.20, stop=1995.31, target=2010.31)
    base.update(kw)
    return j.OpenRecord(**base)


def _close(**kw) -> j.CloseRecord:
    base = dict(closed_at=OPENED + pd.Timedelta(hours=3), exit_price=2010.31, exit_reason="take profit", profit=200.0)
    base.update(kw)
    return j.CloseRecord(**base)


# --- time ------------------------------------------------------------------------------------------------------------------


def test_mt5_server_time_becomes_utc_and_daylight_saving_edges_are_refused() -> None:
    assert j.server_time_to_utc(pd.Timestamp("2026-12-28 10:02"), ATHENS) == OPENED            # winter: UTC+2
    assert j.server_time_to_utc(pd.Timestamp("2026-07-01 10:00"), ATHENS) == pd.Timestamp("2026-07-01 07:00", tz="UTC")
    with pytest.raises(j.JournalError, match="does not exist"):
        j.server_time_to_utc(pd.Timestamp("2026-03-29 03:30"), ATHENS)                       # clocks jump 03:00->04:00
    with pytest.raises(j.JournalError, match="happens twice"):
        j.server_time_to_utc(pd.Timestamp("2026-10-25 03:30"), ATHENS)                       # 03:00-04:00 repeats


# --- refusals ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change, expected", [
    ({"lots": 0.005}, "not one the broker trades"),
    ({"lots": 0.123}, "not one the broker trades"),
    ({"lots": 101.0}, "not one the broker trades"),
    ({"stop": 2001.0}, "stop must be below"),
    ({"target": 1999.0}, "target must be above"),
    ({"direction": "short"}, "stop must be above"),                 # same levels make no sense for a sell
    ({"entry_price": 0.0}, "Enter the price"),
    ({"opened_at": NOW + pd.Timedelta(minutes=1)}, "in the future"),
])
def test_impossible_opens_are_refused(change, expected) -> None:
    problems = j.open_problems(_open(**change), GOLD, NOW)
    assert any(expected in p for p in problems), problems
    assert j.open_problems(_open(), GOLD, NOW) == []
    assert j.open_problems(_open(lots=0.11), GOLD, NOW) == []       # a float like 0.11 is on the 0.01 step


def test_impossible_closes_are_refused() -> None:
    assert any("before the opening" in p for p in j.close_problems(_close(closed_at=OPENED - pd.Timedelta(minutes=1)), OPENED, NOW))
    assert any("in the future" in p for p in j.close_problems(_close(closed_at=NOW + pd.Timedelta(minutes=1)), OPENED, NOW))
    assert any("why the trade closed" in p for p in j.close_problems(_close(exit_reason="vibes"), OPENED, NOW))
    assert j.close_problems(_close(), OPENED, NOW) == []


# --- storage ----------------------------------------------------------------------------------------------------------------


def _ticket_in(path: Path, direction="long", saved=OPENED - pd.Timedelta(minutes=1)) -> int:
    """A saved stage-7 ticket in the same database, as the page would leave it."""
    log = prep.PreparationLog(path)
    with log._connect() as conn:
        cur = conn.execute(
            "INSERT INTO trade_preparations (saved_at, strategy, version, setup_id, direction, broker_symbol, balance, "
            "risk_percent, bid, ask, quote_time, signal_close, entry_estimate, stop, target, exit_at, lots, risk_budget, "
            "loss_at_stop, profit_at_target) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (saved.strftime("%Y-%m-%dT%H:%M:%SZ"), "MLH-1", "0.1", "MLH1-x", direction, "XAUUSD.m", 10000.0, 1.0,
             2000.0, 2000.26, saved.strftime("%Y-%m-%dT%H:%M:%SZ"), 2000.2, 2000.31, 1995.31, 2010.31,
             "2026-12-28T16:30:00Z", 0.20, 100.0, 101.0, 200.0))
        return int(cur.lastrowid)


def test_open_close_and_corrections_are_new_versions_never_edits(tmp_path: Path) -> None:
    db = tmp_path / "live.sqlite"
    book = j.Journal(db)
    tid = book.record_open(_open(), GOLD, NOW)
    assert tid == 1 and book.record_open(_open(), GOLD, NOW) == 2
    with pytest.raises(j.JournalError, match="needs a reason"):
        book.record_open(_open(lots=0.30), GOLD, NOW, trade_id=tid)
    book.record_open(_open(lots=0.30), GOLD, NOW, trade_id=tid, reason="typed 0.20 by mistake")
    assert book.record_close(tid, _close(), NOW) == 1
    with pytest.raises(j.JournalError, match="already closed"):
        book.record_close(tid, _close(profit=210.0), NOW)
    assert book.record_close(tid, _close(profit=300.0), NOW, reason="MT5 shows 300.00") == 2

    rows = book.trades().set_index("trade_id")
    assert rows.loc[tid, "lots"] == 0.30 and rows.loc[tid, "profit"] == 300.0 and rows.loc[tid, "corrections"] == 2
    assert pd.isna(rows.loc[2, "exit_price"]) and rows.loc[2, "corrections"] == 0       # trade 2 still open
    opens, closes = book.history()
    assert opens[opens["trade_id"] == tid]["lots"].tolist() == [0.20, 0.30]            # the original stays visible
    assert pd.isna(closes["correction_reason"].iloc[0]) and closes["correction_reason"].iloc[1] == "MT5 shows 300.00"
    conn = sqlite3.connect(db, isolation_level=None)
    for sql in ("UPDATE trade_opens SET lots = 1", "DELETE FROM trade_opens", "UPDATE trade_closes SET profit = 0",
                "DELETE FROM trade_closes"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute(sql)
    conn.close()
    with pytest.raises(j.JournalError, match="no trade 9"):
        book.record_close(9, _close(), NOW)


def test_ticket_link_takes_the_strategy_and_is_checked(tmp_path: Path) -> None:
    db = tmp_path / "live.sqlite"
    pid = _ticket_in(db)
    book = j.Journal(db)
    tid = book.record_open(_open(preparation_id=pid), GOLD, NOW)
    assert book.trades().iloc[0]["strategy"] == "MLH-1"
    with pytest.raises(j.JournalError, match="already linked to trade 1"):
        book.record_open(_open(preparation_id=pid), GOLD, NOW)
    book.record_open(_open(preparation_id=pid, lots=0.21), GOLD, NOW, trade_id=tid, reason="fix")   # same trade: fine
    with pytest.raises(j.JournalError, match="no saved ticket 99"):
        book.record_open(_open(preparation_id=99), GOLD, NOW)
    sell = _ticket_in(db, direction="short")
    with pytest.raises(j.JournalError, match="other side"):
        book.record_open(_open(preparation_id=sell), GOLD, NOW)
    early = _ticket_in(db, saved=OPENED + pd.Timedelta(minutes=30))
    with pytest.raises(j.JournalError, match="before ticket"):
        book.record_open(_open(preparation_id=early), GOLD, NOW)


# --- review ----------------------------------------------------------------------------------------------------------------


def _trade(**kw) -> dict:
    t = dict(direction="long", opened_at=OPENED, entry_price=2000.41, lots=0.20, stop=1995.31, target=2010.31,
             closed_at=OPENED + pd.Timedelta(hours=3), exit_price=2010.31, profit=198.0, commission=-1.40, swap=0.0)
    t.update(kw)
    return t


TICKET = dict(entry_estimate=2000.31, lots=0.20, stop=1995.31, target=2010.31, balance=10000.0)
OPP = dict(entry_time=pd.Timestamp("2026-12-28 08:00", tz="UTC"), exit_at=pd.Timestamp("2026-12-28 16:30", tz="UTC"))


def test_review_hand_calculated() -> None:
    r = j.review(_trade(), GOLD, TICKET, OPP)
    # Filled at 2000.41 against an expected 2000.31: 0.10 worse x 100 x 0.20 = 2.00 USD.
    assert r["fill_vs_ticket"] == pytest.approx(0.10) and r["fill_vs_ticket_money"] == pytest.approx(2.0)
    # Risk to the stop: 5.10 x 100 x 0.20 = 102.00 USD = 1.02% of 10,000.
    assert r["risk_money"] == pytest.approx(102.0) and r["risk_percent_of_balance"] == pytest.approx(1.02)
    # Prices give 9.90 x 100 x 0.20 = 198.00, matching MT5's profit; net 198.00 - 1.40 = 196.60 = 1.927 R.
    assert r["profit_from_prices"] == pytest.approx(198.0) and abs(r["profit_check"]) < 1e-9
    assert r["net"] == pytest.approx(196.6) and r["r_multiple"] == pytest.approx(196.6 / 102.0)
    assert r["opened_in_window"] and r["notes"] == []


def test_review_sell_and_every_note() -> None:
    sell = _trade(direction="short", entry_price=1999.90, stop=2005.00, target=None, exit_price=2001.90, profit=-40.0,
                  commission=0.0)
    r = j.review(sell, GOLD)
    assert r["profit_from_prices"] == pytest.approx(-40.0)                 # sold 1999.90, bought back 2001.90
    assert r["r_multiple"] == pytest.approx(-40.0 / 102.0)                 # risk 5.10 x 100 x 0.20
    assert any("Not linked" in n for n in r["notes"])

    off = j.review(_trade(lots=0.25, stop=None, target=2020.0, profit=150.0,
                          opened_at=OPENED + pd.Timedelta(minutes=20), closed_at=pd.Timestamp("2026-12-28 17:00", tz="UTC")),
                   GOLD, TICKET, OPP)
    text = " ".join(off["notes"])
    for expected in ("No stop loss", "Volume 0.25 differs", "stop differs", "take profit differs",
                     "after the 15-minute window", "Held past the strategy's time exit", "differs from the typed prices"):
        assert expected in text, (expected, off["notes"])
    assert off["risk_money"] is None and off["r_multiple"] is None
    still_open = j.review(_trade(exit_price=None, closed_at=None), GOLD, TICKET, OPP)
    assert not still_open["closed"] and "net" not in still_open


def test_a_sell_filled_lower_than_planned_is_worse() -> None:
    # Planned to sell at 1999.95; sold at 1999.85: 0.10 less received = worse, 0.10 x 100 x 0.20 = 2.00 USD.
    ticket = dict(entry_estimate=1999.95, lots=0.20, stop=2005.00, target=None, balance=10000.0)
    sell = _trade(direction="short", entry_price=1999.85, stop=2005.00, target=None, exit_price=None, closed_at=None)
    r = j.review(sell, GOLD, ticket)
    assert r["fill_vs_ticket"] == pytest.approx(0.10) and r["fill_vs_ticket_money"] == pytest.approx(2.0)
