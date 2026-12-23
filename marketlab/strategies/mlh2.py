"""MLH-2 v0.1: trend-aligned London-to-afternoon day trade on M15 bars.

A NEW research hypothesis (MarketLab Hypothesis 2). It is NOT Blackswan's EDGE Strategy v2.1, not a
reconstruction of it, and not a modified MLH-1. Rules are in docs/STRATEGY_RULES_MLH2.md, approved by
the owner on 2026-12-23 (docs/DECISIONS.md). Changing any rule here means a new version with its own tests.

What it does, per London weekday (section numbers refer to docs/STRATEGY_RULES_MLH2.md):
  3.1  daily bars from the M15 bars; a trading day ends 17:00 America/New_York; completed days only
  3.2  trend = last completed daily close vs the simple average of the last `trend_days` closes
  3.3  daily ATR = simple average of the last `atr_days` daily true ranges
  3.4  signal at `entry_time` London from the close of the M15 bar that ends then; one trade per day
  3.5  stop = signal close -/+ stop_atr x daily ATR
  3.6  no target; time exit at `exit_time` London (the backtest closes at that bar's open)
  3.7  days skipped are reported with the reason
Next-bar entry and position sizing are done by the backtest and risk modules, not here.

No look-ahead: a day's decision uses daily bars that ENDED at or before the signal time, plus the
signal bar itself, never a later bar.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Optional

import pandas as pd

from marketlab.analysis.daily import build_daily_bars, completed_before, daily_true_range
from marketlab.analysis.opening_range import local_clock, local_to_utc, minutes_of_day, parse_hhmm
from marketlab.research.validation import StrategyUnderTest
from marketlab.signals import TradeProposal

NAME = "MLH-2"
VERSION = "0.1"
TIMEFRAME = "M15"
BAR_MINUTES = 15
APPROVAL = "approved by the owner on 2026-12-23 (docs/DECISIONS.md, 'MLH-2 v0.1 rules approved')"

DEFAULT_PARAMS: dict[str, Any] = {
    "timezone": "Europe/London",
    "day_end_timezone": "America/New_York",
    "day_end": "17:00",
    "trend_days": 20,
    "atr_days": 14,
    "stop_atr": 1.0,
    "entry_time": "08:00",
    "exit_time": "16:30",
}

# One-at-a-time sensitivity values from docs/STRATEGY_RULES_MLH2.md section 4 (development period only).
SENSITIVITY_GRID: dict[str, list[Any]] = {
    "trend_days": [10, 50],
    "stop_atr": [0.5, 1.5],
    "entry_time": ["07:00", "09:00"],
    "exit_time": ["15:30", "20:00"],
}


class StrategyInputError(ValueError):
    """The bars or parameters handed to MLH-2 don't meet its requirements."""


def _check_params(params: Mapping[str, Any]) -> dict[str, Any]:
    unknown = set(params) - set(DEFAULT_PARAMS)
    if unknown:
        raise StrategyInputError(f"unknown MLH-2 parameters: {sorted(unknown)}")
    p = {**DEFAULT_PARAMS, **params}
    entry_m = minutes_of_day(parse_hhmm(p["entry_time"]))
    exit_m = minutes_of_day(parse_hhmm(p["exit_time"]))
    parse_hhmm(p["day_end"])
    if entry_m % BAR_MINUTES or entry_m < BAR_MINUTES:
        raise StrategyInputError("entry_time must be on a 15-minute boundary, 00:15 or later")
    if not entry_m < exit_m:
        raise StrategyInputError("need entry_time < exit_time on the same local day")
    if int(p["trend_days"]) < 1 or int(p["atr_days"]) < 1 or float(p["stop_atr"]) <= 0:
        raise StrategyInputError("trend_days and atr_days must be >= 1 and stop_atr > 0")
    return p


def _check_bars(bars: pd.DataFrame, tz: str) -> None:
    missing = [c for c in ("time_utc", "open", "high", "low", "close") if c not in bars]
    if missing:
        raise StrategyInputError(f"bars are missing columns {missing}")
    t = bars["time_utc"]
    if str(t.dt.tz) != "UTC" or not t.is_monotonic_increasing or t.duplicated().any():
        raise StrategyInputError("bar times must be UTC, sorted and unique")
    _, mins = local_clock(t, tz)
    if (mins % BAR_MINUTES != 0).any() or (t.dt.second != 0).any():
        raise StrategyInputError("MLH-2 needs M15 bars aligned to :00/:15/:30/:45")
    if len(t) > 1 and t.diff().min() < pd.Timedelta(minutes=BAR_MINUTES):
        raise StrategyInputError("bars are closer than 15 minutes apart: MLH-2 needs M15 bars")


def min_completed_days(p: Mapping[str, Any]) -> int:
    """Section 3.7: enough days for the trend average, and for ATR including one prior close."""
    return max(int(p["trend_days"]), int(p["atr_days"])) + 1


def scan_days(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """Apply the rules to every London weekday that has bars. One row per day, with status and numbers."""
    p = _check_params(params or {})
    tz = p["timezone"]
    bars = bars.reset_index(drop=True)
    _check_bars(bars, tz)
    entry_t, exit_t = parse_hhmm(p["entry_time"]), parse_hhmm(p["exit_time"])
    signal_bar_t = (datetime.combine(datetime(2000, 1, 1), entry_t) - timedelta(minutes=BAR_MINUTES)).time()

    daily = build_daily_bars(bars, p["day_end_timezone"], parse_hhmm(p["day_end"]))
    tr = daily_true_range(daily).to_numpy(float)
    closes = daily["close"].to_numpy(float)
    need = min_completed_days(p)
    trend_n, atr_n = int(p["trend_days"]), int(p["atr_days"])

    times = bars["time_utc"]
    by_time = pd.Series(bars.index, index=times)
    london_days = sorted({d for d in local_clock(times, tz)[0] if d.weekday() < 5})

    rows: list[dict[str, Any]] = []
    for day in london_days:
        row: dict[str, Any] = {"day": day, "direction": None, "signal_time": None, "signal_close": None,
                               "last_close": None, "trend_average": None, "atr": None, "completed_days": None,
                               "exit_at": None}
        rows.append(row)
        decision_time = local_to_utc(day, entry_t, tz)   # the moment the signal bar closes: data known then
        exit_at = local_to_utc(day, exit_t, tz)
        signal_bar_open = local_to_utc(day, signal_bar_t, tz)
        if signal_bar_open not in by_time.index:
            row["status"] = f"skipped: no {signal_bar_t:%H:%M} bar"
            continue
        n = completed_before(daily, decision_time)
        row["completed_days"] = n
        if n < need:
            row["status"] = f"skipped: {n} completed days, need {need}"
            continue
        last_close = closes[n - 1]
        average = float(closes[n - trend_n:n].mean())
        atr = float(tr[n - atr_n:n].mean())
        row.update(last_close=float(last_close), trend_average=average, atr=atr)
        if last_close == average:
            row["status"] = "skipped: last close equals the trend average"
            continue
        if not exit_at > decision_time:
            row["status"] = "skipped: exit time is not after the signal"
            continue
        i = int(by_time[signal_bar_open])
        row.update(status="signal", direction="long" if last_close > average else "short",
                   signal_time=signal_bar_open,  # engine convention: open time of the completed signal bar
                   signal_close=float(bars.at[i, "close"]), exit_at=exit_at)
    return pd.DataFrame(rows)


def generate(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> list[TradeProposal]:
    """Trade proposals for every day with a signal. Sizing and entry are left to risk/backtest."""
    p = _check_params(params or {})
    days = scan_days(bars, p)
    if days.empty:
        return []
    k = float(p["stop_atr"])
    proposals = []
    for d in days[days["status"] == "signal"].itertuples(index=False):
        c = d.signal_close
        stop = c - k * d.atr if d.direction == "long" else c + k * d.atr
        side = "above" if d.direction == "long" else "below"
        explanation = (
            f"{NAME} v{VERSION} {d.direction.upper()}: last completed daily close {d.last_close:.2f} is {side} "
            f"the {p['trend_days']}-day average {d.trend_average:.2f}; signal close {c:.2f} at "
            f"{p['entry_time']} {p['timezone']}; stop {stop:.2f} ({k} x daily ATR {d.atr:.2f}); no target; "
            f"time exit {p['exit_time']} {p['timezone']}"
        )
        proposals.append(
            TradeProposal(
                signal_time=d.signal_time, direction=d.direction, stop_price=float(stop), take_profit_price=None,
                setup_id=f"MLH2-{d.day}-{d.direction}", explanation=explanation, exit_at=d.exit_at,
                extra={"last_close": d.last_close, "trend_average": d.trend_average, "atr": d.atr},
            )
        )
    return proposals


def strategy_under_test(params: Optional[Mapping[str, Any]] = None) -> StrategyUnderTest:
    """MLH-2 v0.1 packaged for M5 validation (marked approved: see APPROVAL)."""
    p = _check_params(params or {})
    # Warm-up in M15 bars: enough calendar time for the completed days needed (96 bars a day, x1.5 for weekends).
    warmup = int((min_completed_days(p) + 2) * 96 * 1.5)
    return StrategyUnderTest(name=NAME, version=VERSION, generate=generate, params=p,
                             warmup_bars=warmup, approved=True)
