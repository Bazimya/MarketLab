"""Broker server clock ↔ UTC conversion.

What this file does
-------------------
MT5 writes timestamps in the broker's *server time*, which is often not UTC and
which usually changes with daylight saving. MarketLab works in UTC internally, so
every imported timestamp must be converted, using the clock configured in
config/sessions.yaml (`broker_server_timezone`).

Two ways to describe a server clock are supported:

    "Europe/London"            an IANA timezone name; its own DST rules apply
    "America/New_York +7h"     an IANA zone shifted by whole hours, for brokers whose
                               clock is "New York time plus 7 hours" (so their day
                               starts at 17:00 New York). Only use this if your
                               broker confirms it. It is NOT assumed.

DST creates two kinds of impossible local times, and neither is ever guessed:
- nonexistent: the clock jumps forward (e.g. 01:30 on the spring change day in London);
- ambiguous:   the clock falls back and an hour happens twice.
Such rows get no UTC time (NaT) and are flagged for investigation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

_SPEC = re.compile(r"^(?P<zone>\S+)(?:\s+(?P<sign>[+-])(?P<hours>\d{1,2})h)?$")


@dataclass(frozen=True)
class ServerClock:
    zone: str
    offset_hours: int = 0

    @property
    def spec(self) -> str:
        if self.offset_hours == 0:
            return self.zone
        sign = "+" if self.offset_hours > 0 else "-"
        return f"{self.zone} {sign}{abs(self.offset_hours)}h"


def parse_server_timezone(spec: str) -> ServerClock:
    """Turn a config string like 'Europe/London' or 'America/New_York +7h' into a ServerClock."""
    match = _SPEC.match(spec.strip())
    if not match:
        raise ValueError(f"'{spec}' is not a timezone spec like 'Europe/London' or 'America/New_York +7h'")
    zone = match["zone"]
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"'{zone}' is not a valid IANA timezone name (e.g. 'Europe/London')") from exc
    hours = int(match["hours"] or 0) * (-1 if match["sign"] == "-" else 1)
    if abs(hours) > 14:
        raise ValueError(f"hour shift {hours} is outside -14..+14")
    return ServerClock(zone=zone, offset_hours=hours)


def server_to_utc(server_times: pd.Series, clock: ServerClock) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Convert naive server timestamps to UTC.

    Returns (utc_times, ambiguous_mask, nonexistent_mask). Rows in either mask have NaT as UTC time.
    """
    shifted = server_times - pd.Timedelta(hours=clock.offset_hours)
    strict = shifted.dt.tz_localize(clock.zone, ambiguous="NaT", nonexistent="NaT")
    ambiguous_only = shifted.dt.tz_localize(clock.zone, ambiguous="NaT", nonexistent="shift_forward")
    present = server_times.notna()
    ambiguous = present & ambiguous_only.isna()
    nonexistent = present & strict.isna() & ~ambiguous
    return strict.dt.tz_convert("UTC"), ambiguous, nonexistent


def utc_to_server(utc_times: pd.Series, clock: ServerClock) -> pd.Series:
    """Convert UTC timestamps to naive server wall-clock timestamps."""
    return utc_times.dt.tz_convert(clock.zone).dt.tz_localize(None) + pd.Timedelta(hours=clock.offset_hours)
