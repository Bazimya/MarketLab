"""MLH-1 v0.1: London opening-range breakout on M15 bars.

A NEW research hypothesis (MarketLab Hypothesis 1). It is NOT Blackswan's EDGE Strategy v2.1 and
not a reconstruction of it. Rules R1-R14 are in docs/STRATEGY_RULES.md, approved by the owner on
2026-12-22 (docs/DECISIONS.md). Changing any rule here means a new version (v0.2) with its own tests.

What it does, per London trading day:
  R2/R3  opening range = high/low of the M15 bars opening 08:00-08:59 London; all bars must exist
  R4     skip if range width < min_range_atr x ATR(atr_period), ATR known at the range's last bar
  R5     signals only from bars opening between the end of the range and entry_window_end
  R6/R7  first bar CLOSING above the range high -> long; below the range low -> short
  R8     one trade per day, first breakout only
  R10    stop = opposite side of the range
  R11    target = signal close +/- reward_risk x (distance from signal close to stop)
  R12    exit_at = exit_time London (the backtest closes at that bar's open)
  R9 (next-bar entry) and R14 (sizing) are done by the backtest and risk modules, not here.

No look-ahead: every decision for a day uses only bars up to and including the signal bar.
`scan_days` reports what happened on every day, including why a day had no trade.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

from marketlab.analysis.indicators import atr_sma
from marketlab.analysis.opening_range import local_clock, local_to_utc, minutes_of_day, opening_ranges, parse_hhmm
from marketlab.research.validation import StrategyUnderTest
from marketlab.signals import TradeProposal

NAME = "MLH-1"
VERSION = "0.1"
TIMEFRAME = "M15"
BAR_MINUTES = 15
APPROVAL = "approved by the owner on 2026-12-22 (docs/DECISIONS.md, 'MLH-1 v0.1 rules approved')"

DEFAULT_PARAMS: dict[str, Any] = {
    "timezone": "Europe/London",
    "range_start": "08:00",
    "range_minutes": 60,
    "min_range_atr": 0.5,
    "atr_period": 14,
    "reward_risk": 1.5,
    "entry_window_end": "12:00",
    "exit_time": "16:30",
}

# One-at-a-time sensitivity values from docs/STRATEGY_RULES.md (development period only).
SENSITIVITY_GRID: dict[str, list[Any]] = {
    "range_minutes": [30, 90],
    "min_range_atr": [0.25, 0.75],
    "reward_risk": [1.0, 2.0],
    "entry_window_end": ["11:00", "13:00"],
    "exit_time": ["15:30", "17:30"],
}


class StrategyInputError(ValueError):
    """The bars or parameters handed to MLH-1 don't meet its requirements."""


def _check_params(params: Mapping[str, Any]) -> dict[str, Any]:
    unknown = set(params) - set(DEFAULT_PARAMS)
    if unknown:
        raise StrategyInputError(f"unknown MLH-1 parameters: {sorted(unknown)}")
    p = {**DEFAULT_PARAMS, **params}
    start = parse_hhmm(p["range_start"])
    window_start_m = minutes_of_day(start) + int(p["range_minutes"])
    window_end_m = minutes_of_day(parse_hhmm(p["entry_window_end"]))
    exit_m = minutes_of_day(parse_hhmm(p["exit_time"]))
    if int(p["range_minutes"]) % BAR_MINUTES or int(p["range_minutes"]) <= 0:
        raise StrategyInputError("range_minutes must be a positive multiple of 15")
    if not window_start_m < window_end_m <= exit_m:
        raise StrategyInputError("need: end of opening range < entry_window_end <= exit_time (same local day)")
    if float(p["reward_risk"]) <= 0 or float(p["min_range_atr"]) < 0 or int(p["atr_period"]) < 1:
        raise StrategyInputError("reward_risk must be > 0, min_range_atr >= 0, atr_period >= 1")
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
        raise StrategyInputError("MLH-1 needs M15 bars aligned to :00/:15/:30/:45")
    if len(t) > 1 and t.diff().min() < pd.Timedelta(minutes=BAR_MINUTES):
        raise StrategyInputError("bars are closer than 15 minutes apart: MLH-1 needs M15 bars (rule R1)")


def scan_days(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """Apply the rules to every local day. One row per day that has bars in its opening range.

    Columns: day, status ('signal' or a skip reason), and the numbers behind the decision.
    """
    p = _check_params(params or {})
    tz = p["timezone"]
    bars = bars.reset_index(drop=True)
    _check_bars(bars, tz)
    start = parse_hhmm(p["range_start"])
    window_start_m = minutes_of_day(start) + int(p["range_minutes"])
    window_end_m = minutes_of_day(parse_hhmm(p["entry_window_end"]))
    exit_t = parse_hhmm(p["exit_time"])

    ranges = opening_ranges(bars, tz, start, int(p["range_minutes"]), BAR_MINUTES)
    atr = atr_sma(bars, int(p["atr_period"])).to_numpy(float)
    day_of, mins = local_clock(bars["time_utc"], tz)
    day_arr, min_arr = day_of.to_numpy(), mins.to_numpy()
    close, times = bars["close"].to_numpy(float), bars["time_utc"]

    rows: list[dict[str, Any]] = []
    for r in ranges.itertuples(index=False):
        row: dict[str, Any] = {"day": r.day, "range_high": r.high, "range_low": r.low,
                               "range_bars": f"{r.bars_found}/{r.bars_expected}", "atr": None,
                               "direction": None, "signal_time": None, "signal_close": None}
        rows.append(row)
        if not r.complete:  # R3
            row["status"] = f"skipped: incomplete opening range ({r.bars_found} of {r.bars_expected} bars)"
            continue
        a = atr[int(r.last_bar_index)]
        if np.isnan(a):
            row["status"] = "skipped: not enough earlier bars for ATR"
            continue
        row["atr"] = float(a)
        width = r.high - r.low
        if width < float(p["min_range_atr"]) * a:  # R4: below the threshold is skipped; equal passes
            row["status"] = f"skipped: range {width:.2f} below {p['min_range_atr']} x ATR {a:.2f}"
            continue
        window = np.flatnonzero((day_arr == r.day) & (min_arr >= window_start_m) & (min_arr < window_end_m))
        hit = None
        for i in window:  # R6/R7/R8: first close outside the range
            if close[i] > r.high:
                hit = (i, "long")
                break
            if close[i] < r.low:
                hit = (i, "short")
                break
        if hit is None:
            row["status"] = "no breakout in the entry window"
            continue
        i, direction = hit
        row.update(status="signal", direction=direction, signal_time=times.iloc[i], signal_close=float(close[i]),
                   exit_at=local_to_utc(r.day, exit_t, tz))
    return pd.DataFrame(rows)


def generate(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> list[TradeProposal]:
    """Trade proposals for every day with a signal. Sizing and entry are left to risk/backtest."""
    p = _check_params(params or {})
    days = scan_days(bars, p)
    if days.empty:
        return []
    proposals = []
    rr = float(p["reward_risk"])
    for d in days[days["status"] == "signal"].itertuples(index=False):
        c = d.signal_close
        if d.direction == "long":
            stop = d.range_low                    # R10
            target = c + rr * (c - stop)          # R11
            side = f"closed {c:.2f} above the range high {d.range_high:.2f}"
        else:
            stop = d.range_high
            target = c - rr * (stop - c)
            side = f"closed {c:.2f} below the range low {d.range_low:.2f}"
        explanation = (
            f"{NAME} v{VERSION} {d.direction.upper()}: M15 bar {d.signal_time:%Y-%m-%d %H:%M} UTC {side}; "
            f"London opening range {d.range_low:.2f}-{d.range_high:.2f} (width {d.range_high - d.range_low:.2f}, "
            f"ATR {d.atr:.2f}, minimum {p['min_range_atr']} x ATR); stop {stop:.2f}, target {target:.2f} "
            f"({rr} x risk), time exit {p['exit_time']} {p['timezone']}"
        )
        proposals.append(
            TradeProposal(
                signal_time=d.signal_time, direction=d.direction, stop_price=float(stop),
                take_profit_price=float(target), setup_id=f"MLH1-{d.day}-{d.direction}",
                explanation=explanation, exit_at=d.exit_at,
                extra={"range_high": d.range_high, "range_low": d.range_low, "atr": d.atr},
            )
        )
    return proposals


def strategy_under_test(params: Optional[Mapping[str, Any]] = None) -> StrategyUnderTest:
    """MLH-1 v0.1 packaged for M5 validation (marked approved: see APPROVAL)."""
    p = _check_params(params or {})
    return StrategyUnderTest(name=NAME, version=VERSION, generate=generate, params=p,
                             warmup_bars=int(p["atr_period"]) + 1, approved=True)
