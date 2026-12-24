"""Trade preparation: hand-calculated lot size and money figures, every refusal, and the append-only record.

Contract (config/instruments.yaml, XAUUSD.m): 0.01 price step worth 1.00 USD per lot (100 oz), lots in steps of 0.01,
slippage 5 points = 0.05 against the trade per market or stop fill, no commission.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from marketlab.config import DEFAULT_CONFIG_DIR
from marketlab.live import opportunities as op
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.ui import data_access as da

SIGNAL = pd.Timestamp("2026-12-28 07:45", tz="UTC")
ENTRY = SIGNAL + pd.Timedelta(minutes=15)
NOW = ENTRY + pd.Timedelta(minutes=3)


@pytest.fixture(scope="module")
def models():
    paths = da.Paths(config_dir=DEFAULT_CONFIG_DIR, db_path=Path("x"), data_root=Path("x"), report_dir=Path("x"))
    instrument, costs, max_risk = scanner.trading_models(paths)
    assert (instrument.tick_size, instrument.tick_value, instrument.volume_step) == (0.01, 1.0, 0.01)
    assert costs.slippage_price() == pytest.approx(0.05) and costs.commission_money(1.0) == 0.0
    return instrument, costs, max_risk


def _opp(direction="long", stop=1995.31, target=2010.31, close=2000.20) -> op.Opportunity:
    return op.Opportunity("MLH-1", "0.1", "MLH1-2026-12-28-x", direction, SIGNAL, ENTRY, close, stop, target,
                          pd.Timestamp("2026-12-28 16:30", tz="UTC"), "test")


def _ticket(models, o=None, quote=prep.Quote(2000.00, 2000.26, NOW), balance=10_000.0, risk=1.0, now=NOW,
            problems=(), usable=True) -> prep.Ticket:
    instrument, costs, max_risk = models
    return prep.prepare(o or _opp(), now, list(problems), usable, quote, balance, risk, max_risk, instrument, costs)


def test_buy_ticket_hand_calculated(models) -> None:
    t = _ticket(models)
    # Buy at the ask 2000.26 + 0.05 slippage = 2000.31. Stop 1995.31 is 5.00 away = 500 USD per lot.
    # Budget 1% of 10,000 = 100 USD -> 0.20 lots.
    assert t.usable, t.refusals
    assert t.entry_estimate == pytest.approx(2000.31)
    assert t.lots == pytest.approx(0.20) and t.risk_budget == pytest.approx(100.0)
    # At the stop: (5.00 + 0.05 stop slippage) x 100 USD per 1.00 per lot x 0.20 = 101.00 USD.
    assert t.loss_at_stop == pytest.approx(101.0)
    # At the target 2010.31 (a limit, no slippage): 10.00 x 100 x 0.20 = 200.00 USD.
    assert t.profit_at_target == pytest.approx(200.0)
    assert t.reward_risk == pytest.approx(200.0 / 101.0)
    steps = t.mt5_steps()
    assert "Volume: 0.20" in steps and "Stop Loss: 1995.31" in steps and "Take Profit: 2010.31" in steps
    assert "Press Buy by Market." in steps and any("16:30 London" in s for s in steps)


def test_sell_ticket_hand_calculated_and_rounded_down(models) -> None:
    o = _opp("short", stop=2007.00, target=None, close=2000.10)
    t = _ticket(models, o=o, balance=7_777.0)
    # Sell at the bid 2000.00 - 0.05 = 1999.95. Stop 2007.00 is 7.05 away = 705 USD per lot.
    # Budget 77.77 USD -> 0.1103 lots -> rounded DOWN to 0.11 (never up).
    assert t.usable, t.refusals
    assert t.entry_estimate == pytest.approx(1999.95)
    assert t.lots == pytest.approx(0.11)
    assert t.loss_at_stop == pytest.approx((7.05 + 0.05) * 100 * 0.11)          # 78.10 USD
    assert t.profit_at_target is None and t.reward_risk is None
    assert "Take Profit: leave empty (0.00)" in t.mt5_steps() and "Press Sell by Market." in t.mt5_steps()


@pytest.mark.parametrize("kwargs, expected", [
    ({"now": ENTRY + pd.Timedelta(minutes=15)}, "ENTRY PASSED"),
    ({"problems": ["The agreement check fails"]}, "Live data: The agreement check fails"),
    ({"usable": False}, "No fresh live price"),
    ({"quote": None}, "No fresh live price"),
    ({"risk": 1.5}, "at most 1%"),
    ({"risk": 0.0}, "above 0%"),
    ({"balance": 0.0}, "Enter your account balance"),
    ({"balance": 50.0}, "too small for the minimum lot"),              # 0.50 USD budget < 0.01 lot x 5.05
])
def test_each_refusal(models, kwargs, expected) -> None:
    t = _ticket(models, **kwargs)
    assert not t.usable and any(expected in r for r in t.refusals), t.refusals


def test_price_already_through_the_stop_or_target(models) -> None:
    # A buy's stop and target are triggered by the BID (as in MT5 and the backtest).
    at_stop = _ticket(models, quote=prep.Quote(1995.31, 1995.57, NOW))
    assert any("already reached the stop" in r for r in at_stop.refusals)
    assert at_stop.lots == 0 and at_stop.loss_at_stop is None and at_stop.reward_risk is None   # no fake numbers
    beyond = _ticket(models, quote=prep.Quote(1990.00, 1990.26, NOW))                        # well past the stop
    assert beyond.lots == 0 and beyond.reward_risk is None
    at_target = _ticket(models, quote=prep.Quote(2010.31, 2010.57, NOW))
    assert any("already reached the target" in r for r in at_target.refusals)
    # A sell's stop is triggered by the ASK: bid below the stop but ask at it is already stopped.
    sell = _opp("short", stop=2007.00, target=1990.00, close=2000.10)
    assert any("already reached the stop" in r for r in _ticket(models, o=sell, quote=prep.Quote(2006.80, 2007.00, NOW)).refusals)
    assert _ticket(models, o=sell, quote=prep.Quote(2006.70, 2006.96, NOW)).usable


def test_record_saves_only_usable_tickets_and_never_changes(models, tmp_path: Path) -> None:
    log = prep.PreparationLog(tmp_path / "live.sqlite")
    assert log.last_balance() is None
    with pytest.raises(prep.TicketRefused, match="ENTRY PASSED"):
        log.save(_ticket(models, now=ENTRY + pd.Timedelta(minutes=20)), NOW)
    pid = log.save(_ticket(models), NOW)
    rows = log.entries()
    assert len(rows) == 1 and rows.iloc[0]["preparation_id"] == pid
    assert rows.iloc[0]["lots"] == pytest.approx(0.20) and rows.iloc[0]["loss_at_stop"] == pytest.approx(101.0)
    assert log.last_balance() == 10_000.0
    conn = sqlite3.connect(tmp_path / "live.sqlite", isolation_level=None)
    for sql in ("UPDATE trade_preparations SET lots = 1", "DELETE FROM trade_preparations"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute(sql)
    conn.close()


def test_size_comes_from_the_live_price_not_the_older_signal_close(models) -> None:
    # The price fell 1.69 since the signal bar closed at 2002.00. From the signal close the stop would be 6.69 away
    # (0.14 lots); from the live fill 2000.31 it is 5.00 away, so 0.20 lots keeps the money at risk at 1%.
    t = _ticket(models, o=_opp(close=2002.00))
    assert t.lots == pytest.approx(0.20)
    assert t.loss_at_stop == pytest.approx(101.0)
