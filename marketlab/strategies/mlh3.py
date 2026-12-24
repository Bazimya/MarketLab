"""MLH-3 v0.1: failed break of the previous day's high or low, London/New York session, M15 bars.

A NEW research hypothesis (MarketLab Hypothesis 3). It is NOT Blackswan's EDGE Strategy v2.1, not a
reconstruction of it, and not a modified MLH-1 or MLH-2. Rules are in docs/STRATEGY_RULES_MLH3.md,
approved by the owner on 2026-12-23 (docs/DECISIONS.md). Changing any rule means a new version.

Per London weekday (section numbers refer to docs/STRATEGY_RULES_MLH3.md):
  3.1  PDH/PDL = high/low of the last trading day (ends 17:00 America/New_York) completed before the window
  3.2  only bars opening from window_start up to (not including) window_end, London time
  3.3  short: first bar with high > PDH = break; first bar from the break bar on, opening no later than
       failure_bars x 15 min after the break bar, that CLOSES below PDH = signal; stop = highest high
       break..signal; target = close - reward_risk x risk
  3.4  long: the mirror image at PDL
  3.5  one trade per day (first signal of either side); a side whose break fails to fail in time is done
       for the day; time exit at exit_time London
Next-bar entry and position sizing are done by the backtest and risk modules, not here.

Implementation choices (recorded in docs/DECISIONS.md):
  - "the break bar plus the next N bars" is measured in time (N x 15 minutes after the break bar's open),
    so a gap in the data never stretches the failure window.
  - If both sides signal on the SAME bar, the day is skipped (the order inside the bar is unknown).

No look-ahead: PDH/PDL come from a day that ended before the window opens; break, failure and stop use
bars up to and including the signal bar only.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

import pandas as pd

from marketlab.analysis.daily import build_daily_bars, completed_before
from marketlab.analysis.opening_range import local_clock, local_to_utc, minutes_of_day, parse_hhmm
from marketlab.research.validation import StrategyUnderTest
from marketlab.signals import TradeProposal

NAME = "MLH-3"
VERSION = "0.1"
TIMEFRAME = "M15"
BAR_MINUTES = 15
APPROVAL = "approved by the owner on 2026-12-23 (docs/DECISIONS.md, 'MLH-3 v0.1 rules approved')"

DEFAULT_PARAMS: dict[str, Any] = {
    "timezone": "Europe/London",
    "day_end_timezone": "America/New_York",
    "day_end": "17:00",
    "window_start": "08:00",
    "window_end": "17:00",
    "failure_bars": 3,
    "reward_risk": 1.5,
    "exit_time": "20:00",
}

# One-at-a-time sensitivity values from docs/STRATEGY_RULES_MLH3.md section 4 (development period only).
SENSITIVITY_GRID: dict[str, list[Any]] = {
    "failure_bars": [1, 7],
    "reward_risk": [1.0, 2.0],
    "window_end": ["15:00", "19:00"],
    "exit_time": ["18:00", "21:00"],
}


class StrategyInputError(ValueError):
    """The bars or parameters handed to MLH-3 don't meet its requirements."""


def _check_params(params: Mapping[str, Any]) -> dict[str, Any]:
    unknown = set(params) - set(DEFAULT_PARAMS)
    if unknown:
        raise StrategyInputError(f"unknown MLH-3 parameters: {sorted(unknown)}")
    p = {**DEFAULT_PARAMS, **params}
    start_m = minutes_of_day(parse_hhmm(p["window_start"]))
    end_m = minutes_of_day(parse_hhmm(p["window_end"]))
    exit_m = minutes_of_day(parse_hhmm(p["exit_time"]))
    parse_hhmm(p["day_end"])
    if start_m % BAR_MINUTES or end_m % BAR_MINUTES:
        raise StrategyInputError("window_start and window_end must be on 15-minute boundaries")
    if not start_m < end_m < exit_m:
        raise StrategyInputError("need window_start < window_end < exit_time on the same local day")
    if int(p["failure_bars"]) < 0 or float(p["reward_risk"]) <= 0:
        raise StrategyInputError("failure_bars must be >= 0 and reward_risk > 0")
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
        raise StrategyInputError("MLH-3 needs M15 bars aligned to :00/:15/:30/:45")
    if len(t) > 1 and t.diff().min() < pd.Timedelta(minutes=BAR_MINUTES):
        raise StrategyInputError("bars are closer than 15 minutes apart: MLH-3 needs M15 bars")


def scan_days(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> pd.DataFrame:
    """Apply the rules to every London weekday that has window bars. One row per day, with status and numbers."""
    p = _check_params(params or {})
    tz = p["timezone"]
    bars = bars.reset_index(drop=True)
    _check_bars(bars, tz)
    start_m = minutes_of_day(parse_hhmm(p["window_start"]))
    end_m = minutes_of_day(parse_hhmm(p["window_end"]))
    window_start_t, exit_t = parse_hhmm(p["window_start"]), parse_hhmm(p["exit_time"])
    max_wait = pd.Timedelta(minutes=BAR_MINUTES * int(p["failure_bars"]))

    daily = build_daily_bars(bars, p["day_end_timezone"], parse_hhmm(p["day_end"]))
    day_of, mins = local_clock(bars["time_utc"], tz)
    in_window = (mins >= start_m) & (mins < end_m)
    times, high, low, close = bars["time_utc"], bars["high"], bars["low"], bars["close"]

    rows: list[dict[str, Any]] = []
    for day, idx in bars.index[in_window].to_series().groupby(day_of[in_window].to_numpy()):
        if day.weekday() >= 5:
            continue
        row: dict[str, Any] = {"day": day, "pdh": None, "pdl": None, "direction": None, "signal_time": None,
                               "signal_close": None, "stop": None, "break_time": None, "exit_at": None}
        rows.append(row)
        n = completed_before(daily, local_to_utc(day, window_start_t, tz))
        if n == 0:
            row["status"] = "skipped: no completed previous day"
            continue
        pdh, pdl = float(daily["high"].iloc[n - 1]), float(daily["low"].iloc[n - 1])
        row.update(pdh=pdh, pdl=pdl)

        sides = {"short": {"break": None, "done": False}, "long": {"break": None, "done": False}}
        signals: list[tuple[str, int]] = []
        for i in idx:
            for side, s in sides.items():
                if s["done"]:
                    continue
                if s["break"] is None and (high[i] > pdh if side == "short" else low[i] < pdl):
                    s["break"] = i
                if s["break"] is None:
                    continue
                if times[i] - times[s["break"]] > max_wait:
                    s["done"] = True            # the break did not fail in time: this side is finished today
                    continue
                if close[i] < pdh if side == "short" else close[i] > pdl:
                    signals.append((side, i))
                    s["done"] = True
            if signals:
                break
        if not signals:
            row["status"] = "no failed break in the window"
            continue
        if len(signals) > 1:
            row["status"] = "skipped: both sides signalled on the same bar"
            continue
        side, i = signals[0]
        b = sides[side]["break"]
        stop = float(high[b:i + 1].max()) if side == "short" else float(low[b:i + 1].min())
        c = float(close[i])
        if (stop - c if side == "short" else c - stop) <= 0:
            row["status"] = "skipped: stop distance not positive"
            continue
        row.update(status="signal", direction=side, signal_time=times[i], signal_close=c, stop=stop,
                   break_time=times[b], exit_at=local_to_utc(day, exit_t, tz))
    return pd.DataFrame(rows)


def generate(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> list[TradeProposal]:
    """Trade proposals for every day with a signal. Sizing and entry are left to risk/backtest."""
    p = _check_params(params or {})
    days = scan_days(bars, p)
    if days.empty:
        return []
    rr = float(p["reward_risk"])
    proposals = []
    for d in days[days["status"] == "signal"].itertuples(index=False):
        c, stop = d.signal_close, d.stop
        if d.direction == "short":
            target = c - rr * (stop - c)
            story = f"traded above the previous day's high {d.pdh:.2f} then closed back below it at {c:.2f}"
        else:
            target = c + rr * (c - stop)
            story = f"traded below the previous day's low {d.pdl:.2f} then closed back above it at {c:.2f}"
        explanation = (
            f"{NAME} v{VERSION} {d.direction.upper()}: failed break - price {story} "
            f"(break bar {d.break_time:%Y-%m-%d %H:%M} UTC, signal bar {d.signal_time:%H:%M} UTC); "
            f"stop {stop:.2f} at the failed break's extreme, target {target:.2f} ({rr} x risk), "
            f"time exit {p['exit_time']} {p['timezone']}"
        )
        proposals.append(
            TradeProposal(
                signal_time=d.signal_time, direction=d.direction, stop_price=float(stop),
                take_profit_price=float(target), setup_id=f"MLH3-{d.day}-{d.direction}",
                explanation=explanation, exit_at=d.exit_at,
                extra={"pdh": d.pdh, "pdl": d.pdl, "break_time": str(d.break_time)},
            )
        )
    return proposals


def strategy_under_test(params: Optional[Mapping[str, Any]] = None) -> StrategyUnderTest:
    """MLH-3 v0.1 packaged for M5 validation (marked approved: see APPROVAL)."""
    p = _check_params(params or {})
    # Warm-up: enough M15 bars to always include the previous completed trading day, across a weekend.
    return StrategyUnderTest(name=NAME, version=VERSION, generate=generate, params=p,
                             warmup_bars=4 * 96, approved=True)
