"""The trade simulator, checked against trades calculated by hand.

All prices are fictional. Instrument: 1.00 price move = 100 USD per lot, spread 0.20,
slippage 0.05, commission 7 USD per lot round trip (see fictional.py).
"""

from __future__ import annotations

import pytest

from marketlab.backtest.engine import BacktestDataError, BacktestSettings, run_backtest
from marketlab.instruments.costs import CostScenario
from marketlab.signals import TradeProposal
from tests.test_backtest.fictional import bars, models, ts

SETTINGS = BacktestSettings(timeframe="M5", starting_balance=10_000.0, risk_per_trade_percent=1.0)

BARS = bars(
    [
        ("2024-01-15 10:00", 100.0, 100.5, 99.8, 100.2),   # 0 long signal bar
        ("2024-01-15 10:05", 100.2, 100.6, 100.0, 100.5),  # 1 long entry
        ("2024-01-15 10:10", 100.5, 102.5, 100.4, 102.0),  # 2 long target hit
        ("2024-01-15 10:15", 102.0, 102.2, 101.5, 101.8),  # 3 short signal bar
        ("2024-01-15 10:20", 101.8, 102.0, 101.6, 101.9),  # 4 short entry
        ("2024-01-15 10:25", 101.9, 103.0, 100.0, 101.0),  # 5 stop AND target touched -> ambiguous
    ]
)
LONG = TradeProposal(ts("2024-01-15 10:00"), "long", stop_price=99.0, take_profit_price=102.0, setup_id="L1")
SHORT = TradeProposal(ts("2024-01-15 10:15"), "short", stop_price=102.6, take_profit_price=100.5, setup_id="S1")


def _run(bar_data=BARS, proposals=(LONG, SHORT), scenario=CostScenario(), settings=SETTINGS):
    instrument, costs = models(scenario)
    return run_backtest(bar_data, list(proposals), instrument, costs, settings)


def test_long_take_profit_by_hand() -> None:
    t = _run().trades.iloc[0]
    # Sizing reference = signal close 100.20 + spread 0.20 = 100.40; stop distance 1.40
    # Budget 100 USD / 140 per lot = 0.714 -> 0.71 lots
    assert t["lots"] == 0.71
    # Entry: next bar open 100.20 + spread 0.20 + slippage 0.05 = 100.45, at 10:05 (not 10:00!)
    assert t["entry_time"] == ts("2024-01-15 10:05")
    assert t["entry_fill"] == pytest.approx(100.45)
    # Bar 2 high 102.5 >= target 102.0 -> limit fill exactly at 102.00
    assert (t["exit_reason"], t["exit_fill"], t["ambiguous"]) == ("take_profit", 102.0, False)
    # Before costs: 102.00 - 100.20 = 1.80 -> 1.80 * 100 * 0.71 = 127.80
    assert t["gross_pnl"] == pytest.approx(127.80)
    assert t["spread_cost"] == pytest.approx(14.20)      # 0.20 * 100 * 0.71
    assert t["slippage_cost"] == pytest.approx(3.55)     # 0.05 * 100 * 0.71
    assert t["commission"] == pytest.approx(4.97)        # 7.00 * 0.71
    assert t["swap"] == 0
    assert t["net_pnl"] == pytest.approx(105.08)         # 127.80 - 14.20 - 3.55 - 4.97
    assert t["planned_risk"] == pytest.approx(99.40)
    assert t["r_multiple"] == pytest.approx(105.08 / 99.40)
    assert t["planned_rr"] == pytest.approx(1.60 / 1.40)  # (102.00 - 100.40) / 1.40


def test_short_ambiguous_bar_is_counted_as_stop_by_hand() -> None:
    t = _run().trades.iloc[1]
    # Balance now 10,105.08 -> budget 101.0508; reference = signal close 101.80 (shorts sell at bid)
    # Stop distance 0.80 -> 80 per lot -> 1.263 -> 1.26 lots
    assert t["lots"] == 1.26
    assert t["entry_fill"] == pytest.approx(101.75)       # bid open 101.80 - slippage 0.05
    # Bar 5: ask high 103.20 >= 102.60 AND ask low 100.20 <= 100.50 -> both touched -> stop first
    assert (t["exit_reason"], t["ambiguous"]) == ("stop", True)
    assert t["exit_fill"] == pytest.approx(102.65)        # 102.60 + slippage 0.05
    assert t["net_pnl"] == pytest.approx(-122.22)         # -0.90*100*1.26 = -113.40, minus commission 8.82
    assert t["spread_cost"] == pytest.approx(25.20)       # 0.20 * 100 * 1.26 (paid on the buy-back)
    assert t["slippage_cost"] == pytest.approx(12.60)     # (0.05 + 0.05) * 100 * 1.26
    assert t["balance_after"] == pytest.approx(9982.86)


def test_entry_is_never_on_the_signal_bar() -> None:
    trades = _run().trades
    assert (trades["entry_time"] > trades["signal_time"]).all()


def test_future_bars_do_not_change_past_trades() -> None:
    # No look-ahead: the long trade closed on bar 2, so changing everything after bar 2
    # (or deleting it) must not change that trade.
    full = _run(proposals=[LONG]).trades.iloc[0]
    changed = BARS.copy()
    changed.loc[3:, ["open", "high", "low", "close"]] = [[50.0, 51.0, 49.0, 50.5]] * 3
    for variant in (changed, BARS.iloc[:3]):
        t = _run(bar_data=variant, proposals=[LONG]).trades.iloc[0]
        assert (t["exit_time"], t["net_pnl"]) == (full["exit_time"], pytest.approx(full["net_pnl"]))


def test_gap_through_stop_fills_at_the_worse_open() -> None:
    data = bars(
        [
            ("2024-01-15 10:00", 100.0, 100.5, 99.8, 100.2),
            ("2024-01-15 10:05", 100.2, 100.6, 100.0, 100.5),
            ("2024-01-15 10:10", 98.0, 98.5, 97.5, 98.2),  # opens below the 99.00 stop
        ]
    )
    t = _run(bar_data=data, proposals=[LONG]).trades.iloc[0]
    assert (t["exit_reason"], t["gap_fill"]) == ("stop", True)
    assert t["exit_fill"] == pytest.approx(97.95)  # open 98.00 - slippage, worse than the stop


def test_gap_through_target_is_not_credited() -> None:
    data = bars(
        [
            ("2024-01-15 10:00", 100.0, 100.5, 99.8, 100.2),
            ("2024-01-15 10:05", 100.2, 100.6, 100.0, 100.5),
            ("2024-01-15 10:10", 105.0, 105.5, 104.5, 105.2),  # opens far above the 102.00 target
        ]
    )
    t = _run(bar_data=data, proposals=[LONG]).trades.iloc[0]
    assert t["exit_fill"] == 102.0 and t["gap_fill"]


def test_one_position_at_a_time() -> None:
    early_short = TradeProposal(ts("2024-01-15 10:05"), "short", stop_price=101.5, take_profit_price=99.0)
    result = _run(proposals=[LONG, early_short])
    assert len(result.trades) == 1
    assert "already open" in result.rejected[0]["reason"]


@pytest.mark.parametrize(
    "proposal, reason",
    [
        (TradeProposal(ts("2024-01-15 10:01"), "long", 99.0, 102.0), "not the open time of a bar"),
        (TradeProposal(ts("2024-01-15 10:00"), "long", 101.0, 102.0), "stop is on the wrong side"),
        (TradeProposal(ts("2024-01-15 10:00"), "short", 99.0), "stop is on the wrong side"),
        (TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, 100.3), "take-profit is on the wrong side"),
        (TradeProposal(ts("2024-01-15 10:25"), "long", 99.0), "no bar after"),
    ],
)
def test_invalid_proposals_are_rejected_with_a_reason(proposal, reason) -> None:
    result = _run(proposals=[proposal])
    assert result.trades.empty and reason in result.rejected[0]["reason"]


def test_open_position_at_end_of_data_is_closed_and_marked() -> None:
    no_target = TradeProposal(ts("2024-01-15 10:00"), "long", stop_price=99.0)
    t = _run(proposals=[no_target]).trades.iloc[0]
    assert t["exit_reason"] == "end_of_data"
    assert t["exit_fill"] == pytest.approx(100.95)  # last close 101.00 - slippage


def test_zero_cost_run_differs_only_by_costs() -> None:
    zero = _run(proposals=[LONG], scenario=CostScenario("zero", zero_cost=True)).trades.iloc[0]
    # No spread or slippage: reference 100.20, distance 1.20 -> 100/120 = 0.83 lots; entry 100.20
    assert zero["lots"] == 0.83 and zero["entry_fill"] == pytest.approx(100.20)
    assert zero["net_pnl"] == pytest.approx(zero["gross_pnl"])


def test_unusable_bars_are_refused() -> None:
    bad = BARS.copy()
    bad.loc[2, "high"] = 90.0  # high below low
    with pytest.raises(BacktestDataError, match="impossible"):
        _run(bar_data=bad)
    with pytest.raises(BacktestDataError, match="increasing"):
        _run(bar_data=BARS.iloc[::-1])


# --- time exit (added for MLH-1 rule R12) -----------------------------------------------------


def test_long_time_exit_by_hand() -> None:
    # Entry bar 1: ask open 100.20 + 0.20 spread + 0.05 slip = 100.45.
    # Size: ref = signal close 100.20 + 0.20 = 100.40; stop 99.00 -> 1.40 = 140 USD/lot; risk 100 -> 0.71 lots.
    # exit_at 10:12 -> first bar at/after is 10:15 (open 102.00): bid 102.00 - 0.05 slip = 101.95.
    # Net = (101.95 - 100.45) * 100 * 0.71 - commission 7 * 0.71 = 106.50 - 4.97 = 101.53.
    p = TradeProposal(ts("2024-01-15 10:00"), "long", stop_price=99.0, exit_at=ts("2024-01-15 10:12"))
    t = _run(proposals=[p]).trades.iloc[0]
    assert t["exit_reason"] == "time_exit"
    assert t["exit_time"] == ts("2024-01-15 10:15")
    assert t["lots"] == pytest.approx(0.71)
    assert t["exit_fill"] == pytest.approx(101.95)
    assert t["net_pnl"] == pytest.approx(101.53)


def test_short_time_exit_by_hand() -> None:
    # Entry bar 1: bid open 100.20 - 0.05 = 100.15. Size: ref 100.20, stop 101.00 -> 80 USD/lot -> 1.25 lots.
    # exit_at 10:10 -> bar 2 open: ask 100.50 + 0.20 = 100.70, + 0.05 slip = 100.75.
    # Net = (100.15 - 100.75) * 100 * 1.25 - 7 * 1.25 = -75.00 - 8.75 = -83.75.
    p = TradeProposal(ts("2024-01-15 10:00"), "short", stop_price=101.0, exit_at=ts("2024-01-15 10:10"))
    t = _run(proposals=[p]).trades.iloc[0]
    assert (t["exit_reason"], t["exit_fill"], t["lots"]) == ("time_exit", pytest.approx(100.75), pytest.approx(1.25))
    assert t["net_pnl"] == pytest.approx(-83.75)


def test_target_before_time_exit_wins_and_late_time_exit_falls_back_to_end_of_data() -> None:
    early_target = TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, 102.0, exit_at=ts("2024-01-15 10:20"))
    assert _run(proposals=[early_target]).trades.iloc[0]["exit_reason"] == "take_profit"
    beyond = TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, exit_at=ts("2024-01-16 00:00"))
    assert _run(proposals=[beyond]).trades.iloc[0]["exit_reason"] == "end_of_data"


def test_time_exit_at_or_before_entry_is_rejected() -> None:
    p = TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, exit_at=ts("2024-01-15 10:03"))
    result = _run(proposals=[p])
    assert result.trades.empty and "time exit" in result.rejected[0]["reason"]
    with pytest.raises(ValueError, match="after signal_time"):
        TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, exit_at=ts("2024-01-15 10:00"))


def test_gap_through_stop_at_the_time_exit_bar_is_a_stop() -> None:
    gap_bars = bars([
        ("2024-01-15 10:00", 100.0, 100.5, 99.8, 100.2),
        ("2024-01-15 10:05", 100.2, 100.6, 100.0, 100.5),
        ("2024-01-15 10:10", 98.0, 98.5, 97.5, 98.2),   # opens below the 99.00 stop
    ])
    p = TradeProposal(ts("2024-01-15 10:00"), "long", 99.0, exit_at=ts("2024-01-15 10:10"))
    t = _run(bar_data=gap_bars, proposals=[p]).trades.iloc[0]
    assert (t["exit_reason"], bool(t["gap_fill"]), t["exit_fill"]) == ("stop", True, pytest.approx(97.95))
