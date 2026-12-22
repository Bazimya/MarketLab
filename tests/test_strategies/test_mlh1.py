"""MLH-1 v0.1: every rule tested on hand-built bars, plus no-look-ahead and pipeline checks.

Prices here are invented test numbers, not market data.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketlab.backtest.engine import BacktestSettings, run_backtest
from marketlab.strategies import mlh1
from marketlab.strategies.mlh1 import StrategyInputError, generate, scan_days
from tests.test_backtest.fictional import models

ROOT = Path(__file__).resolve().parents[2]
SUMMER = "2024-07-01"  # BST: London = UTC+1
WINTER = "2024-01-03"  # GMT: London = UTC


def london_day(day: str, overrides: dict[str, tuple] | None = None, start="05:00", end="17:15", drop=()):
    """M15 bars for one day, stamped in London time and converted to UTC.

    Baseline bar: open 100, high 100.5, low 99.5, close 100 (true range 1.0).
    Opening-range bars 08:00-08:45: high 101, low 99 (true range 2.0) -> range 99-101.
    """
    rows = []
    for t in pd.date_range(f"{day} {start}", f"{day} {end}", freq="15min"):
        hhmm = t.strftime("%H:%M")
        if hhmm in drop:
            continue
        o, h, l, c = (100.0, 101.0, 99.0, 100.0) if "08:00" <= hhmm < "09:00" else (100.0, 100.5, 99.5, 100.0)
        if overrides and hhmm in overrides:
            o, h, l, c = overrides[hhmm]
        rows.append((t, o, h, l, c))
    df = pd.DataFrame(rows, columns=["time_utc", "open", "high", "low", "close"])
    df["time_utc"] = df["time_utc"].dt.tz_localize("Europe/London").dt.tz_convert("UTC")
    return df


BREAKOUT_UP = (100.0, 101.6, 100.0, 101.5)
BREAKOUT_DOWN = (100.0, 100.0, 98.4, 98.5)


# --- R2-R12 by hand ------------------------------------------------------------------------------


def test_long_signal_by_hand_in_summer_time() -> None:
    [p] = generate(london_day(SUMMER, {"09:30": BREAKOUT_UP}))
    assert p.direction == "long"
    assert p.signal_time == pd.Timestamp("2024-07-01 08:30", tz="UTC")   # 09:30 London
    assert p.stop_price == 99.0                                          # R10: range low
    assert p.take_profit_price == pytest.approx(101.5 + 1.5 * 2.5)       # R11: 105.25
    assert p.exit_at == pd.Timestamp("2024-07-01 15:30", tz="UTC")       # R12: 16:30 London
    assert p.setup_id == "MLH1-2024-07-01-long"
    assert "MLH-1 v0.1 LONG" in p.explanation and "99.00-101.00" in p.explanation


def test_short_signal_by_hand_in_winter_time() -> None:
    [p] = generate(london_day(WINTER, {"10:00": BREAKOUT_DOWN}))
    assert (p.direction, p.stop_price) == ("short", 101.0)
    assert p.take_profit_price == pytest.approx(98.5 - 1.5 * 2.5)        # 94.75
    assert p.signal_time == pd.Timestamp("2024-01-03 10:00", tz="UTC")
    assert p.exit_at == pd.Timestamp("2024-01-03 16:30", tz="UTC")


@pytest.mark.parametrize(
    "bar_time, expect_signal",
    [("09:00", True), ("11:45", True), ("12:00", False), ("08:45", False)],
)
def test_entry_window_boundaries(bar_time, expect_signal) -> None:
    # 08:45 is part of the range itself (it widens the range instead of breaking it).
    days = scan_days(london_day(SUMMER, {bar_time: BREAKOUT_UP}))
    assert (days.iloc[0]["status"] == "signal") is expect_signal


def test_close_exactly_at_the_range_high_is_not_a_breakout() -> None:
    days = scan_days(london_day(SUMMER, {"09:30": (100.0, 101.5, 100.0, 101.0)}))
    assert days.iloc[0]["status"] == "no breakout in the entry window"


def test_wick_above_the_range_without_a_close_is_not_a_breakout() -> None:
    assert generate(london_day(SUMMER, {"09:30": (100.0, 103.0, 100.0, 100.8)})) == []


def test_only_the_first_breakout_of_the_day_counts() -> None:
    proposals = generate(london_day(SUMMER, {"09:30": BREAKOUT_UP, "10:00": BREAKOUT_DOWN, "10:30": BREAKOUT_UP}))
    assert [p.direction for p in proposals] == ["long"]


def test_missing_range_bar_means_no_trade() -> None:
    days = scan_days(london_day(SUMMER, {"09:30": BREAKOUT_UP}, drop=("08:30",)))
    assert days.iloc[0]["status"].startswith("skipped: incomplete opening range (3 of 4")


def test_minimum_range_size_boundary() -> None:
    # atr_period 4: the 4 true ranges ending at 08:45 are the range bars (2.0 each) -> ATR 2.0; width 2.0.
    bars = london_day(SUMMER, {"09:30": BREAKOUT_UP})
    assert scan_days(bars, {"atr_period": 4, "min_range_atr": 1.0}).iloc[0]["status"] == "signal"   # equal passes
    skipped = scan_days(bars, {"atr_period": 4, "min_range_atr": 1.01}).iloc[0]
    assert skipped["status"].startswith("skipped: range 2.00 below") and skipped["atr"] == pytest.approx(2.0)


def test_atr_needs_enough_earlier_bars() -> None:
    days = scan_days(london_day(SUMMER, {"09:30": BREAKOUT_UP}, start="08:00"))
    assert days.iloc[0]["status"] == "skipped: not enough earlier bars for ATR"


def test_parameters_change_behaviour_as_documented() -> None:
    bars = london_day(SUMMER, {"09:30": BREAKOUT_UP})
    [p] = generate(bars, {"reward_risk": 2.0, "exit_time": "15:30"})
    assert p.take_profit_price == pytest.approx(101.5 + 2.0 * 2.5)
    assert p.exit_at == pd.Timestamp("2024-07-01 14:30", tz="UTC")
    # 30-minute range (08:00-08:29): the entry window then opens at 08:30.
    early = london_day(SUMMER, {"08:30": BREAKOUT_UP}, start="04:00")  # enough history for ATR(14) by 08:15
    assert scan_days(early, {"range_minutes": 30}).iloc[0]["status"] == "signal"


def test_bad_inputs_are_refused() -> None:
    with pytest.raises(StrategyInputError, match="unknown"):
        generate(london_day(SUMMER), {"lookback": 3})
    with pytest.raises(StrategyInputError, match="entry_window_end"):
        generate(london_day(SUMMER), {"entry_window_end": "17:00"})
    five_min = london_day(SUMMER)
    five_min = pd.concat([five_min, five_min.assign(time_utc=five_min["time_utc"] + pd.Timedelta(minutes=5))])
    with pytest.raises(StrategyInputError, match="M15"):
        generate(five_min.sort_values("time_utc").reset_index(drop=True))


# --- no look-ahead --------------------------------------------------------------------------------


def _random_m15(days=30, seed=11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    t = pd.date_range("2024-03-18", periods=days * 96, freq="15min", tz="UTC")   # spans the DST change
    t = t[t.day_of_week < 5]
    c = 2000 + np.cumsum(rng.normal(0, 0.7, len(t)))
    o = np.r_[2000.0, c[:-1]]
    spread = np.abs(rng.normal(0, 0.4, (2, len(t))))
    return pd.DataFrame({"time_utc": t, "open": o, "high": np.maximum(o, c) + spread[0],
                         "low": np.minimum(o, c) - spread[1], "close": c})


def test_no_look_ahead_truncation_and_future_scrambling() -> None:
    bars = _random_m15()
    full = generate(bars)
    assert len(full) > 10
    rng = np.random.default_rng(5)
    for cut in [full[i].signal_time for i in (2, 7, 12)] + [pd.Timestamp("2024-03-29 08:30", tz="UTC")]:
        expected = [p for p in full if p.signal_time < cut]
        assert generate(bars[bars["time_utc"] < cut]) == expected
        # Replace every future bar with wild prices: the past must not move.
        future = bars["time_utc"] >= cut
        scrambled = bars.copy()
        shift = rng.normal(0, 50, future.sum())
        for col in ("open", "high", "low", "close"):
            scrambled.loc[future, col] = scrambled.loc[future, col] + shift
        assert [p for p in generate(scrambled) if p.signal_time < cut] == expected


# --- integration -----------------------------------------------------------------------------------


def test_backtest_closes_an_mlh1_trade_at_the_london_time_exit() -> None:
    bars = london_day(SUMMER, {"09:30": BREAKOUT_UP}).assign(spread=np.nan)
    instrument, costs = models()
    result = run_backtest(bars, generate(bars), instrument, costs,
                          BacktestSettings(timeframe="M15", starting_balance=10_000.0, risk_per_trade_percent=1.0))
    t = result.trades.iloc[0]
    assert t["entry_time"] == pd.Timestamp("2024-07-01 08:45", tz="UTC")   # next bar after the 09:30 London signal
    assert (t["exit_reason"], t["exit_time"]) == ("time_exit", pd.Timestamp("2024-07-01 15:30", tz="UTC"))
    assert t["swap"] == 0.0  # flat before rollover


def test_packaged_for_validation_as_the_approved_version() -> None:
    s = mlh1.strategy_under_test()
    assert (s.name, s.version, s.approved, s.warmup_bars) == ("MLH-1", "0.1", True, 15)
    assert set(mlh1.SENSITIVITY_GRID) <= set(mlh1.DEFAULT_PARAMS)


def test_runs_inside_the_m5_pipeline(tmp_path: Path, ready_config_dir: Path) -> None:
    from marketlab.config import load_config
    from marketlab.research.registry import ExperimentRegistry
    from marketlab.research.validation import ValidationContext, run_validation

    rng = np.random.default_rng(2)
    t = pd.date_range("2024-01-01", "2024-12-31 23:45", freq="15min", tz="UTC")
    t = t[t.day_of_week < 5]
    c = 2000 + np.cumsum(rng.normal(0, 0.7, len(t)))
    o = np.r_[2000.0, c[:-1]]
    bars = pd.DataFrame({"time_utc": t, "open": o, "high": np.maximum(o, c) + 0.3,
                         "low": np.minimum(o, c) - 0.3, "close": c, "spread": np.nan})
    ctx = ValidationContext(bars=bars, timeframe="M15", dataset_id="synthetic", dataset_hash="0" * 64,
                            config=load_config(ready_config_dir), registry=ExperimentRegistry(tmp_path / "db.sqlite"),
                            report_dir=tmp_path / "reports")
    outcome = run_validation(mlh1.strategy_under_test(), ctx, folds=2, param_grid={"reward_risk": [1.0]})
    assert outcome.verdict in {"PASS", "FAIL", "INCONCLUSIVE"}   # approved and no failed runs -> never INVALID
    assert all("error" not in r for r in outcome.runs)
    assert ctx.registry.list_holdout_events() == []


# --- the approved rules can't change silently -----------------------------------------------------

APPROVED_RULES_SHA256 = "1373ce2a7d6649142c645d54199e69252d34dd27f90f915e9a0e7c3938e17889"


def test_approved_rules_document_is_unchanged() -> None:
    """If docs/STRATEGY_RULES.md changes, MLH-1 needs a new version and a decision record."""
    digest = hashlib.sha256((ROOT / "docs" / "STRATEGY_RULES.md").read_bytes()).hexdigest()
    assert digest == APPROVED_RULES_SHA256, "STRATEGY_RULES.md changed: bump MLH-1's version and record the decision"
