"""Resampling with hand-computed expected candles."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlab.data.resample import resample_bars
from marketlab.timeutils import parse_server_timezone


def _bars(rows):
    """rows: (utc time, open, high, low, close, tick_volume)."""
    df = pd.DataFrame(rows, columns=["time_utc", "open", "high", "low", "close", "tick_volume"])
    df["time_utc"] = pd.to_datetime(df["time_utc"]).dt.tz_localize("UTC")
    df["volume"] = np.nan
    df["spread"] = 20.0
    return df


M1 = _bars(
    [
        ("2024-01-15 10:00", 100.0, 101.0, 99.5, 100.5, 10),
        ("2024-01-15 10:01", 100.5, 102.0, 100.0, 101.5, 11),
        ("2024-01-15 10:02", 101.5, 101.8, 100.8, 101.0, 12),
        ("2024-01-15 10:03", 101.0, 999.0, 100.9, 101.2, 13),  # bogus high; marked as an error below
        ("2024-01-15 10:04", 101.2, 101.4, 98.0, 99.0, 14),
        ("2024-01-15 10:05", 99.0, 99.5, 98.5, 99.2, 15),
        ("2024-01-15 10:06", 99.2, 99.9, 99.1, 99.8, 16),
        # 10:07 - 10:11 missing (gap)
        ("2024-01-15 10:12", 99.8, 100.2, 99.7, 100.0, 17),
    ]
)
ERRORS = np.array([False, False, False, True, False, False, False, False])


def test_m1_to_m5_by_hand() -> None:
    candles, info = resample_bars(M1, ERRORS, "M1", "M5", clock=None)
    # Hand computation:
    #  10:00 bucket uses 10:00, 10:01, 10:02, 10:04 (10:03 excluded):
    #     open 100.0, high max(101.0,102.0,101.8,101.4)=102.0, low min(99.5,100.0,100.8,98.0)=98.0,
    #     close 99.0, tick volume 10+11+12+14=47, 4 of 5 bars -> incomplete
    #  10:05 bucket uses 10:05, 10:06: open 99.0 high 99.9 low 98.5 close 99.8 tv 31, incomplete
    #  10:10 bucket uses 10:12 only: open 99.8 high 100.2 low 99.7 close 100.0 tv 17, incomplete
    assert list(candles["time_utc"].dt.strftime("%H:%M")) == ["10:00", "10:05", "10:10"]
    assert list(candles["open"]) == [100.0, 99.0, 99.8]
    assert list(candles["high"]) == [102.0, 99.9, 100.2]
    assert list(candles["low"]) == [98.0, 98.5, 99.7]
    assert list(candles["close"]) == [99.0, 99.8, 100.0]
    assert list(candles["tick_volume"]) == [47.0, 31.0, 17.0]
    assert list(candles["source_bar_count"]) == [4, 2, 1]
    assert not candles["complete"].any()
    assert candles["volume"].isna().all()  # no volume data -> no invented zeros
    assert info["excluded"]["error_flagged_rows"] == 1


def test_gaps_are_preserved_no_candle_is_invented() -> None:
    candles, _ = resample_bars(M1, ERRORS, "M1", "M5", clock=None)
    # 10:07-10:11 had no data; the 10:10 candle exists only because of the 10:12 bar,
    # and there is no candle for any bucket without source bars.
    assert len(candles) == 3


def test_complete_candle_when_all_source_bars_present() -> None:
    candles, _ = resample_bars(M1, np.zeros(len(M1), bool), "M1", "M5", clock=None)
    assert candles.loc[0, "source_bar_count"] == 5 and bool(candles.loc[0, "complete"])
    assert candles.loc[0, "high"] == 999.0  # without the error flag the bogus bar would be used


def test_repeated_identical_duplicates_count_once() -> None:
    doubled = pd.concat([M1.iloc[[0]], M1], ignore_index=True)
    candles, info = resample_bars(doubled, np.zeros(len(doubled), bool), "M1", "M5", clock=None)
    assert candles.loc[0, "tick_volume"] == 10 + 11 + 12 + 13 + 14
    assert info["excluded"]["repeated_identical_duplicates"] == 1


def test_daily_candles_on_server_clock_vs_utc() -> None:
    # NY+7 in January = UTC+2, so the server day starts at 22:00 UTC.
    h1 = _bars([("2024-01-15 21:00", 1, 2, 0.5, 1.5, 1), ("2024-01-15 22:00", 1.5, 3, 1, 2, 1)])
    server, _ = resample_bars(h1, np.zeros(2, bool), "H1", "D1", clock=parse_server_timezone("America/New_York +7h"))
    assert list(server["time_utc"].dt.strftime("%Y-%m-%d %H:%M")) == ["2024-01-14 22:00", "2024-01-15 22:00"]
    utc, _ = resample_bars(h1, np.zeros(2, bool), "H1", "D1", clock=None)
    assert list(utc["time_utc"].dt.strftime("%Y-%m-%d %H:%M")) == ["2024-01-15 00:00"]


@pytest.mark.parametrize("source, target", [("M5", "M1"), ("M15", "M15"), ("H4", "D1x"), ("M30", "M5")])
def test_impossible_resampling_is_refused(source: str, target: str) -> None:
    with pytest.raises(ValueError):
        resample_bars(M1, ERRORS, source, target, clock=None)
