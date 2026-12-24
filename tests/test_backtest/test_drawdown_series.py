"""equity_and_drawdown: hand-calculated balances, peaks and drawdowns; agrees with compute_metrics."""

from __future__ import annotations

import pandas as pd
import pytest

from marketlab.backtest.metrics import equity_and_drawdown


def _trades(balances: list[float]) -> pd.DataFrame:
    t = pd.date_range("2024-01-02 08:00", periods=len(balances), freq="1D", tz="UTC")
    return pd.DataFrame({"entry_time": t, "exit_time": t + pd.Timedelta(hours=4), "balance_after": balances})


def test_hand_calculated_series() -> None:
    # start 1000 -> 1100 (peak) -> 990 -> 1045 -> 1210 (new peak)
    s = equity_and_drawdown(_trades([1100, 990, 1045, 1210]), 1000)
    assert s["balance"].tolist() == [1000, 1100, 990, 1045, 1210]
    assert s["peak"].tolist() == [1000, 1100, 1100, 1100, 1210]
    assert s["drawdown"].tolist() == pytest.approx([0, 0, 110, 55, 0])
    assert s["drawdown_percent"].tolist() == pytest.approx([0, 0, 10.0, 5.0, 0])
    assert s["return_percent"].tolist() == pytest.approx([0, 10.0, -1.0, 4.5, 21.0])
    assert s["time"].iloc[0] == pd.Timestamp("2024-01-02 08:00", tz="UTC")       # start point at the first entry


def test_matches_the_headline_max_drawdown() -> None:
    from marketlab.backtest.metrics import compute_metrics

    trades = _trades([1100, 990, 1045, 1210])
    s = equity_and_drawdown(trades, 1000)
    trades = trades.assign(net_pnl=[100, -110, 55, 165], gross_pnl=[100, -110, 55, 165], spread_cost=0.0,
                           slippage_cost=0.0, commission=0.0, swap=0.0, r_multiple=[1, -1, 0.5, 1.5],
                           holding=pd.Timedelta(hours=4), planned_rr=None, ambiguous=False, gap_fill=False,
                           exit_reason="take_profit", direction="long")
    m = compute_metrics(trades, 1000, None, None)
    assert s["drawdown"].max() == pytest.approx(m["max_drawdown"])
    assert s["drawdown_percent"].max() == pytest.approx(m["max_drawdown_percent"])


def test_no_trades_gives_an_empty_series() -> None:
    assert equity_and_drawdown(pd.DataFrame(columns=["entry_time", "exit_time", "balance_after"]), 1000).empty
