"""Which configured trading sessions a UTC moment falls in (config/sessions.yaml).

Each session has a start and end time in its own IANA timezone, so daylight saving is
handled by the timezone rules. A session whose end is before its start crosses midnight.
A session includes its start minute and excludes its end minute.
"""

from __future__ import annotations

from datetime import time

import pandas as pd

from marketlab.config import SessionsConfig, SessionWindow


def _parse(hh_mm: str) -> time:
    hours, minutes = hh_mm.split(":")
    return time(int(hours), int(minutes))


def in_session(moment_utc: pd.Timestamp, window: SessionWindow) -> bool:
    local = moment_utc.tz_convert(window.timezone).time()
    start, end = _parse(window.start), _parse(window.end)
    if start <= end:
        return start <= local < end
    return local >= start or local < end


def session_names(moment_utc: pd.Timestamp, sessions: SessionsConfig) -> list[str]:
    return [name for name, window in sessions.sessions.items() if in_session(moment_utc, window)]
