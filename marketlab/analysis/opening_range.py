"""Opening range: the high and low of the bars in a fixed local-clock window each day.

Local clock times use an IANA timezone (for example Europe/London), so daylight saving is handled
by the timezone rules and no fixed UTC offset is ever assumed. Bars are stamped with their OPEN time.

No look-ahead: a day's range uses only the bars inside the window. It becomes known when the window
ends (`ready_at_utc`). A day with any expected bar missing is marked incomplete. Missing bars are
never filled in.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pandas as pd

COLUMNS = ["day", "high", "low", "bars_found", "bars_expected", "complete", "last_bar_index", "ready_at_utc"]


def parse_hhmm(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except (TypeError, ValueError):
        raise ValueError(f"time must be 'HH:MM', got {value!r}") from None


def minutes_of_day(t: time) -> int:
    return t.hour * 60 + t.minute


def local_to_utc(day, t: time, tz: str) -> pd.Timestamp:
    """A local clock time on a local date, as UTC. Refuses times that don't exist or occur twice (DST)."""
    local = pd.Timestamp(datetime.combine(day, t))
    return local.tz_localize(tz, ambiguous="raise", nonexistent="raise").tz_convert("UTC")


def local_clock(times_utc: pd.Series, tz: str) -> tuple[pd.Series, pd.Series]:
    """(local date, local minutes since midnight) for each UTC bar time."""
    local = times_utc.dt.tz_convert(tz)
    return local.dt.date, local.dt.hour * 60 + local.dt.minute


def opening_ranges(bars: pd.DataFrame, tz: str, start: time, minutes: int, bar_minutes: int) -> pd.DataFrame:
    """One row per local date that has at least one bar inside [start, start + minutes)."""
    if minutes <= 0 or minutes % bar_minutes != 0:
        raise ValueError(f"range length {minutes} min must be a positive multiple of the bar length {bar_minutes} min")
    start_m = minutes_of_day(start)
    if start_m + minutes >= 24 * 60:
        raise ValueError("an opening range must end before local midnight")
    day, mins = local_clock(bars["time_utc"], tz)
    inside = (mins >= start_m) & (mins < start_m + minutes)
    if not inside.any():
        return pd.DataFrame(columns=COLUMNS)
    sel = bars.loc[inside, ["high", "low"]].assign(day=day[inside].to_numpy(), idx=bars.index[inside])
    grouped = sel.groupby("day", sort=True).agg(high=("high", "max"), low=("low", "min"),
                                                bars_found=("high", "size"), last_bar_index=("idx", "max"))
    out = grouped.reset_index()
    out["bars_expected"] = minutes // bar_minutes
    out["complete"] = out["bars_found"] == out["bars_expected"]
    end = (datetime.combine(datetime(2000, 1, 1), start) + timedelta(minutes=minutes)).time()
    out["ready_at_utc"] = [local_to_utc(d, end, tz) for d in out["day"]]
    return out[COLUMNS]
