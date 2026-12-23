"""MLH-2 v0.1: daily bars, every rule on hand-built bars, no-look-ahead checks and the pipeline.

Prices here are invented test numbers, not market data.

Hand-built series: M15 bars on weekdays, 00:00-23:45 UTC (Friday until the New York day end). Price is
constant within each New York trading day at level L_k = 1000 + step x k, except one bar at 12:00 UTC
with high L_k + 1 and low L_k - 1. So every daily bar has high - low = 2 and, with a step of +/-1, a
true range of exactly 2 (hand check: max(2, |H - prevC|, |L - prevC|) = max(2, 2, 0) = 2). Daily ATR = 2.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketlab.analysis.daily import build_daily_bars, completed_before, daily_true_range
from marketlab.backtest.engine import BacktestSettings, run_backtest
from marketlab.strategies import mlh2
from marketlab.strategies.mlh2 import StrategyInputError, generate, scan_days
from tests.test_backtest.fictional import models

ROOT = Path(__file__).resolve().parents[2]
APPROVED_RULES_SHA256 = "5bd2a3f67c0159572e99fefe125d9523597fc6ecb6f7e042d4baae56f6231de6"


def ny_day_label(t: pd.Timestamp) -> date:
    """The New York trading day (ends 17:00 New York) a bar opening at t belongs to, computed independently."""
    local = t.tz_convert("America/New_York")
    return (local + pd.Timedelta(days=1)).date() if local.hour >= 17 else local.date()


def series(start: str, weekdays: int, step: float = 1.0) -> pd.DataFrame:
    days = pd.bdate_range(start, periods=weekdays)
    rows = []
    for d in days:
        for t in pd.date_range(f"{d.date()} 00:00", f"{d.date()} 23:45", freq="15min", tz="UTC"):
            if d.weekday() == 4 and ny_day_label(t) != d.date():
                break                                   # Friday stops at the New York day end
            rows.append(t)
    t = pd.Series(rows)
    labels = t.map(ny_day_label)
    index = {lab: k for k, lab in enumerate(sorted(set(labels)))}
    level = labels.map(index).astype(float) * step + 1000.0
    bars = pd.DataFrame({"time_utc": t, "open": level, "high": level, "low": level, "close": level})
    noon = t.dt.strftime("%H:%M") == "12:00"
    bars.loc[noon, "high"] += 1.0
    bars.loc[noon, "low"] -= 1.0
    return bars


def level_at(bars: pd.DataFrame, t: str) -> float:
    return float(bars.loc[bars["time_utc"] == pd.Timestamp(t, tz="UTC"), "close"].iloc[0])


# --- daily bars ----------------------------------------------------------------------------------------


def test_daily_bar_boundary_is_17_00_new_york_in_winter_and_summer() -> None:
    t = pd.Series(pd.to_datetime(["2024-01-15 21:45", "2024-01-15 22:00", "2024-07-15 20:45", "2024-07-15 21:00"], utc=True))
    bars = pd.DataFrame({"time_utc": t, "open": [1.0, 2, 3, 4], "high": [1.0, 2, 3, 4], "low": [1.0, 2, 3, 4],
                         "close": [1.0, 2, 3, 4]})
    daily = build_daily_bars(bars)
    assert daily["day"].tolist() == [date(2024, 1, 15), date(2024, 1, 16), date(2024, 7, 15), date(2024, 7, 16)]
    assert daily["end_utc"].tolist() == [pd.Timestamp(x, tz="UTC") for x in
                                         ("2024-01-15 22:00", "2024-01-16 22:00", "2024-07-15 21:00", "2024-07-16 21:00")]


def test_daily_ohlc_and_true_range_by_hand() -> None:
    t = pd.Series(pd.to_datetime(["2024-01-15 10:00", "2024-01-15 11:00", "2024-01-16 10:00"], utc=True))
    bars = pd.DataFrame({"time_utc": t, "open": [10.0, 11, 20], "high": [12.0, 13, 21], "low": [9.0, 10, 14],
                         "close": [11.0, 12, 15]})
    daily = build_daily_bars(bars)
    assert daily[["open", "high", "low", "close", "bars"]].values.tolist() == [[10, 13, 9, 12, 2], [20, 21, 14, 15, 1]]
    tr = daily_true_range(daily)
    assert np.isnan(tr.iloc[0]) and tr.iloc[1] == 9.0       # max(21-14=7, |21-12|=9, |14-12|=2)


def test_a_day_counts_as_complete_only_from_its_end() -> None:
    daily = build_daily_bars(series("2024-01-08", 3))
    end = daily["end_utc"].iloc[0]
    assert completed_before(daily, end - pd.Timedelta(minutes=1)) == 0
    assert completed_before(daily, end) == 1


# --- rules ---------------------------------------------------------------------------------------------


def test_uptrend_goes_long_with_the_hand_calculated_stop() -> None:
    bars = series("2024-01-01", 30, step=1.0)
    days = scan_days(bars)
    first = days[days["status"] == "signal"].iloc[0]
    expected_day = pd.bdate_range("2024-01-01", periods=30)[21].date()   # 21 completed weekdays before it
    assert first["day"] == expected_day and first["completed_days"] == 21
    assert first["direction"] == "long" and first["atr"] == pytest.approx(2.0)
    [p] = [p for p in generate(bars) if p.setup_id == f"MLH2-{expected_day}-long"]
    close = level_at(bars, f"{expected_day} 07:45")
    assert p.signal_time == pd.Timestamp(f"{expected_day} 07:45", tz="UTC")      # winter: London = UTC
    assert p.stop_price == pytest.approx(close - 2.0) and p.take_profit_price is None
    assert p.exit_at == pd.Timestamp(f"{expected_day} 16:30", tz="UTC")


def test_downtrend_goes_short() -> None:
    bars = series("2024-01-01", 30, step=-1.0)
    p = generate(bars)[0]
    close = level_at(bars, p.signal_time.strftime("%Y-%m-%d %H:%M"))
    assert p.direction == "short" and p.stop_price == pytest.approx(close + 2.0)


def test_flat_market_has_no_direction() -> None:
    bars = series("2024-01-01", 30, step=0.0)
    days = scan_days(bars)
    assert generate(bars) == []
    assert (days["status"].str.startswith("skipped: last close equals")).sum() > 0


def test_fewer_than_21_completed_days_never_trades() -> None:
    assert generate(series("2024-01-01", 21, step=1.0)) == []      # the 21st weekday has only 20 completed
    days = scan_days(series("2024-01-01", 21, step=1.0))
    assert days["status"].iloc[-1] == "skipped: 20 completed days, need 21"


def test_missing_signal_bar_skips_the_day() -> None:
    bars = series("2024-01-01", 30)
    target = pd.bdate_range("2024-01-01", periods=30)[25].date()
    bars = bars[bars["time_utc"] != pd.Timestamp(f"{target} 07:45", tz="UTC")].reset_index(drop=True)
    days = scan_days(bars).set_index("day")
    assert days.loc[target, "status"] == "skipped: no 07:45 bar"


def test_summer_times_follow_london_clock() -> None:
    bars = series("2024-06-03", 30)
    p = generate(bars)[0]
    assert p.signal_time.strftime("%H:%M") == "06:45"   # 07:45 London (BST) = 06:45 UTC
    assert p.exit_at.strftime("%H:%M") == "15:30"


def test_parameters_are_checked() -> None:
    for bad in ({"stop_atr": 0}, {"trend_days": 0}, {"entry_time": "08:10"}, {"entry_time": "17:00"}, {"nope": 1}):
        with pytest.raises(StrategyInputError):
            scan_days(series("2024-01-01", 3), bad)
    with pytest.raises(StrategyInputError, match="M15"):
        scan_days(series("2024-01-01", 3).iloc[::3].assign(time_utc=lambda d: d["time_utc"] + pd.Timedelta(minutes=5)))


# --- no look-ahead -------------------------------------------------------------------------------------


def test_bars_after_the_signal_bar_never_change_the_trade() -> None:
    bars = series("2024-01-01", 40, step=1.0)
    rng = np.random.default_rng(1)
    for p in generate(bars)[:5]:
        scrambled = bars.copy()
        future = scrambled["time_utc"] > p.signal_time
        shift = rng.normal(0, 50, future.sum())
        for col in ("open", "high", "low", "close"):
            scrambled.loc[future, col] = scrambled.loc[future, col] + shift
        assert [q for q in generate(scrambled) if q.signal_time == p.signal_time] == [p]


def test_the_unfinished_trading_day_is_not_used() -> None:
    """Bars of the signal day before the signal bar belong to a day that hasn't ended: they must not count."""
    bars = series("2024-01-01", 30, step=1.0)
    p = generate(bars)[0]
    day_start = pd.Timestamp(f"{p.signal_time.date() - pd.Timedelta(days=1)} 22:00", tz="UTC")
    today = (bars["time_utc"] >= day_start) & (bars["time_utc"] < p.signal_time)
    changed = bars.copy()
    changed.loc[today, ["open", "close"]] = 5000.0
    changed.loc[today, "high"] = 5001.0
    changed.loc[today, "low"] = 1.0
    [q] = [q for q in generate(changed) if q.signal_time == p.signal_time]
    assert (q.direction, q.stop_price) == (p.direction, p.stop_price)


# --- integration ---------------------------------------------------------------------------------------


def test_backtest_runs_mlh2_trades_and_closes_them_at_the_time_exit() -> None:
    bars = series("2024-01-01", 30, step=1.0).assign(spread=np.nan)
    instrument, costs = models()
    result = run_backtest(bars, generate(bars), instrument, costs,
                          BacktestSettings(timeframe="M15", starting_balance=10_000.0, risk_per_trade_percent=1.0))
    t = result.trades.iloc[0]
    day = t["signal_time"].date() if hasattr(t["signal_time"], "date") else pd.Timestamp(t["signal_time"]).date()
    assert pd.Timestamp(t["entry_time"]) == pd.Timestamp(f"{day} 08:00", tz="UTC")   # next bar after 07:45
    assert (t["exit_reason"], pd.Timestamp(t["exit_time"])) == ("time_exit", pd.Timestamp(f"{day} 16:30", tz="UTC"))
    assert t["swap"] == 0.0


def test_registered_and_marked_approved() -> None:
    from marketlab.strategies import APPROVED_STRATEGIES

    assert APPROVED_STRATEGIES["MLH-2"] is mlh2
    s = mlh2.strategy_under_test()
    assert s.approved and (s.name, s.version) == ("MLH-2", "0.1") and s.warmup_bars >= 21 * 96


def test_rules_document_is_frozen() -> None:
    """If docs/STRATEGY_RULES_MLH2.md changes, MLH-2 needs a new version and a decision record."""
    digest = hashlib.sha256((ROOT / "docs" / "STRATEGY_RULES_MLH2.md").read_bytes()).hexdigest()
    assert digest == APPROVED_RULES_SHA256, "STRATEGY_RULES_MLH2.md changed: bump MLH-2's version and record it"
