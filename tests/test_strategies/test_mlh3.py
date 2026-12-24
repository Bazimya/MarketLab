"""MLH-3 v0.1: every rule on hand-built bars, no-look-ahead checks and the pipeline.

Prices here are invented test numbers, not market data. All test days are in January (London = UTC,
New York day ends 22:00 UTC).

Hand-built days: Monday 2024-01-15 is the previous trading day, flat at 100 except one bar at 12:00
with high 102 and low 98, so PDH = 102 and PDL = 98. Tuesday 2024-01-16 is flat at 100 (high/low
100.2/99.8) unless a test overrides a bar.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketlab.backtest.engine import BacktestSettings, run_backtest
from marketlab.strategies import mlh3
from marketlab.strategies.mlh3 import StrategyInputError, generate, scan_days
from tests.test_backtest.fictional import models

ROOT = Path(__file__).resolve().parents[2]
APPROVED_RULES_SHA256 = "f4404d8ece7ee93224a9f2276fe9d2644ef21d0b36a1696e8d9e80fef39c271f"
TUE = "2024-01-16"


def two_days(overrides: dict[str, tuple] | None = None, drop=()) -> pd.DataFrame:
    """Mon 00:00-21:45 UTC (previous day) and Tue 00:00-21:45 UTC. overrides: {'HH:MM' on Tuesday: (o,h,l,c)}."""
    rows = []
    for t in pd.date_range("2024-01-15 00:00", "2024-01-15 21:45", freq="15min", tz="UTC"):
        rows.append((t, 100.0, 102.0, 98.0, 100.0) if t.strftime("%H:%M") == "12:00" else (t, 100.0, 100.2, 99.8, 100.0))
    for t in pd.date_range(f"{TUE} 00:00", f"{TUE} 21:45", freq="15min", tz="UTC"):
        hhmm = t.strftime("%H:%M")
        if hhmm in drop:
            continue
        o, h, l, c = (overrides or {}).get(hhmm, (100.0, 100.2, 99.8, 100.0))
        rows.append((t, o, h, l, c))
    return pd.DataFrame(rows, columns=["time_utc", "open", "high", "low", "close"])


def tuesday(days: pd.DataFrame) -> pd.Series:
    return days.set_index("day").loc[pd.Timestamp(TUE).date()]


# --- rules ---------------------------------------------------------------------------------------------


def test_previous_day_levels_come_from_the_completed_day() -> None:
    row = tuesday(scan_days(two_days({"03:00": (100, 150, 50, 100)})))   # wild bar BEFORE the window, same day
    assert (row["pdh"], row["pdl"]) == (102.0, 98.0)
    assert row["status"] == "no failed break in the window"            # 03:00 is outside 08:00-17:00


def test_failed_break_of_the_high_goes_short_with_hand_stop_and_target() -> None:
    bars = two_days({"10:00": (100, 103.0, 99.8, 102.5),     # break: high above 102, close still above
                     "10:15": (102.5, 103.5, 101.0, 101.5)})  # failure: close back below 102
    [p] = generate(bars)
    assert p.direction == "short" and p.signal_time == pd.Timestamp(f"{TUE} 10:15", tz="UTC")
    assert p.stop_price == 103.5                         # highest high from break bar to signal bar
    assert p.take_profit_price == pytest.approx(98.5)    # 101.5 - 1.5 x (103.5 - 101.5)
    assert p.exit_at == pd.Timestamp(f"{TUE} 20:00", tz="UTC")


def test_failed_break_of_the_low_goes_long() -> None:
    bars = two_days({"09:00": (100, 100.2, 97.0, 97.5), "09:15": (97.5, 99.0, 96.5, 98.5)})
    [p] = generate(bars)
    assert p.direction == "long" and p.stop_price == 96.5
    assert p.take_profit_price == pytest.approx(98.5 + 1.5 * 2.0)


def test_the_break_bar_itself_can_be_the_failure() -> None:
    [p] = generate(two_days({"11:00": (100, 103.0, 99.9, 101.0)}))
    assert p.signal_time == pd.Timestamp(f"{TUE} 11:00", tz="UTC") and p.stop_price == 103.0


def test_failure_must_come_within_one_hour_then_the_side_is_done() -> None:
    late = two_days({"10:00": (100, 103.0, 101.0, 102.5), "10:15": (102.5, 103.0, 102.1, 102.5),
                     "10:30": (102.5, 103.0, 102.1, 102.5), "10:45": (102.5, 103.0, 102.1, 102.5),
                     "11:00": (102.5, 102.8, 101.0, 101.5),            # back below, but 4 bars after the break
                     "14:00": (100, 103.0, 99.9, 101.0)})              # a later break-and-fail is ignored too
    assert generate(late) == []
    in_time = two_days({"10:00": (100, 103.0, 101.0, 102.5), "10:15": (102.5, 103.0, 102.1, 102.5),
                        "10:30": (102.5, 103.0, 102.1, 102.5), "10:45": (102.5, 102.8, 101.0, 101.5)})
    assert generate(in_time)[0].signal_time == pd.Timestamp(f"{TUE} 10:45", tz="UTC")   # 3rd bar after: allowed


def test_only_one_trade_per_day() -> None:
    bars = two_days({"10:00": (100, 103.0, 99.9, 101.0), "13:00": (100, 100.2, 97.0, 99.0)})
    assert [p.direction for p in generate(bars)] == ["short"]


def test_both_sides_on_the_same_bar_skips_the_day() -> None:
    row = tuesday(scan_days(two_days({"10:00": (100, 103.0, 97.0, 100.0)})))
    assert row["status"] == "skipped: both sides signalled on the same bar"


def test_window_bounds() -> None:
    assert generate(two_days({"07:45": (100, 103.0, 99.9, 101.0)})) == []        # before 08:00
    assert generate(two_days({"17:00": (100, 103.0, 99.9, 101.0)})) == []        # 17:00 is not in the window
    assert len(generate(two_days({"16:45": (100, 103.0, 99.9, 101.0)}))) == 1    # last window bar


def test_first_day_has_no_previous_day() -> None:
    bars = two_days()
    monday_only = bars[bars["time_utc"] < pd.Timestamp(TUE, tz="UTC")]
    assert scan_days(monday_only)["status"].tolist() == ["skipped: no completed previous day"]


def test_summer_window_uses_london_time() -> None:
    bars = two_days().assign(time_utc=lambda d: d["time_utc"] + pd.Timedelta(days=182))   # 2024-07-15/16, BST
    row = scan_days(bars).iloc[-1]
    assert row["status"] == "no failed break in the window"


def test_parameters_are_checked() -> None:
    for bad in ({"reward_risk": 0}, {"failure_bars": -1}, {"window_end": "21:00"}, {"window_start": "08:10"},
                {"nope": 1}):
        with pytest.raises(StrategyInputError):
            scan_days(two_days(), bad)


# --- no look-ahead -------------------------------------------------------------------------------------


def test_bars_after_the_signal_bar_never_change_the_trade() -> None:
    bars = two_days({"10:00": (100, 103.0, 99.8, 102.5), "10:15": (102.5, 103.5, 101.0, 101.5)})
    [p] = generate(bars)
    rng = np.random.default_rng(3)
    for _ in range(5):
        scrambled = bars.copy()
        future = scrambled["time_utc"] > p.signal_time
        shift = rng.normal(0, 5, future.sum())
        for col in ("open", "high", "low", "close"):
            scrambled.loc[future, col] = scrambled.loc[future, col] + shift
        assert [q for q in generate(scrambled) if q.signal_time == p.signal_time] == [p]


# --- integration ---------------------------------------------------------------------------------------


def test_backtest_takes_the_mlh3_target() -> None:
    bars = two_days({"10:00": (100, 103.0, 99.8, 102.5), "10:15": (102.5, 103.5, 101.0, 101.5),
                     "10:30": (101.5, 101.6, 100.0, 100.5), "10:45": (100.5, 100.6, 97.0, 98.0)}).assign(spread=np.nan)
    instrument, costs = models()
    result = run_backtest(bars, generate(bars), instrument, costs,
                          BacktestSettings(timeframe="M15", starting_balance=10_000.0, risk_per_trade_percent=1.0))
    t = result.trades.iloc[0]
    assert pd.Timestamp(t["entry_time"]) == pd.Timestamp(f"{TUE} 10:30", tz="UTC")   # next bar after the signal
    assert t["exit_reason"] == "take_profit" and t["swap"] == 0.0


def test_registered_and_marked_approved() -> None:
    from marketlab.strategies import APPROVED_STRATEGIES

    assert APPROVED_STRATEGIES["MLH-3"] is mlh3
    s = mlh3.strategy_under_test()
    assert s.approved and (s.name, s.version) == ("MLH-3", "0.1")


def test_rules_document_is_frozen() -> None:
    """If docs/STRATEGY_RULES_MLH3.md changes, MLH-3 needs a new version and a decision record."""
    digest = hashlib.sha256((ROOT / "docs" / "STRATEGY_RULES_MLH3.md").read_bytes()).hexdigest()
    assert digest == APPROVED_RULES_SHA256, "STRATEGY_RULES_MLH3.md changed: bump MLH-3's version and record it"


def test_stop_covers_the_whole_failed_break_not_just_the_signal_bar() -> None:
    bars = two_days({"10:00": (100, 104.0, 101.0, 102.5),     # break bar makes the extreme: 104
                     "10:15": (102.5, 103.0, 101.0, 101.5)})  # signal bar high only 103
    [p] = generate(bars)
    assert p.stop_price == 104.0 and p.take_profit_price == pytest.approx(101.5 - 1.5 * 2.5)
