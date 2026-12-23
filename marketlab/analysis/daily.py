"""Daily bars built from intraday bars, with a trading day that ends at a fixed local clock time.

The default trading day ends at 17:00 America/New_York, the usual end of the gold trading day. The
day labelled D runs from 17:00 New York on D-1 to 17:00 New York on D. An IANA zone is used, so
daylight saving is handled and no fixed UTC offset is assumed.

No look-ahead: each daily bar carries `end_utc`, the moment it is complete. Code that uses a daily
bar at time t must only use bars whose end_utc <= t (see `completed_before`). Missing intraday bars
are never filled in. A day is simply built from the bars that exist.
"""

from __future__ import annotations

from datetime import time, timedelta

import pandas as pd

from marketlab.analysis.opening_range import local_to_utc

DAILY_COLUMNS = ["day", "open", "high", "low", "close", "bars", "end_utc"]


def build_daily_bars(bars: pd.DataFrame, tz: str = "America/New_York", day_end: time = time(17, 0)) -> pd.DataFrame:
    """One row per trading day that has at least one intraday bar. Bars are stamped with their OPEN time."""
    if bars.empty:
        return pd.DataFrame(columns=DAILY_COLUMNS)
    local = bars["time_utc"].dt.tz_convert(tz)
    # Shift so the day's end becomes local midnight: a bar opening at or after 17:00 belongs to the next day.
    shift = timedelta(hours=24 - day_end.hour, minutes=-day_end.minute) if (day_end.hour or day_end.minute) else timedelta(0)
    label = (local.dt.tz_localize(None) + shift).dt.date
    grouped = bars.assign(day=label.to_numpy()).groupby("day", sort=True)
    daily = grouped.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                        close=("close", "last"), bars=("close", "size")).reset_index()
    daily["end_utc"] = [local_to_utc(d, day_end, tz) for d in daily["day"]]
    return daily[DAILY_COLUMNS]


def daily_true_range(daily: pd.DataFrame) -> pd.Series:
    """Largest of high-low, |high - previous close|, |low - previous close|. NaN for the first day."""
    prev = daily["close"].shift(1)
    tr = pd.concat([daily["high"] - daily["low"], (daily["high"] - prev).abs(), (daily["low"] - prev).abs()], axis=1)
    return tr.max(axis=1).where(prev.notna())


def completed_before(daily: pd.DataFrame, moment: pd.Timestamp) -> int:
    """How many leading daily bars are complete at `moment` (end_utc <= moment)."""
    return int(daily["end_utc"].searchsorted(moment.tz_convert("UTC"), side="right"))
