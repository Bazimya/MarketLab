"""Indicators and opening range: hand-calculated values, DST handling, no look-ahead."""

from __future__ import annotations

from datetime import date, time

import numpy as np
import pandas as pd
import pytest

from marketlab.analysis.indicators import atr_sma, true_range
from marketlab.analysis.opening_range import local_to_utc, opening_ranges


def _bars(rows):
    df = pd.DataFrame(rows, columns=["time_utc", "open", "high", "low", "close"])
    df["time_utc"] = pd.to_datetime(df["time_utc"]).dt.tz_localize("UTC")
    return df


HAND = _bars([
    ("2024-01-02 08:00", 9.6, 10.0, 9.0, 9.5),
    ("2024-01-02 08:15", 10.6, 11.0, 10.5, 10.8),   # gap up: TR = |11.0 - 9.5| = 1.5
    ("2024-01-02 08:30", 10.0, 10.2, 9.2, 9.4),     # TR = max(1.0, |10.2-10.8|=0.6, |9.2-10.8|=1.6) = 1.6
])


def test_true_range_by_hand() -> None:
    tr = true_range(HAND)
    assert np.isnan(tr.iloc[0])  # no previous close: unknown, not guessed
    assert tr.iloc[1:].tolist() == pytest.approx([1.5, 1.6])


def test_atr_is_a_simple_mean_and_never_uses_later_rows() -> None:
    atr = atr_sma(HAND, 2)
    assert atr.iloc[:2].isna().all()
    assert atr.iloc[2] == pytest.approx((1.5 + 1.6) / 2)
    longer = pd.concat([HAND, _bars([("2024-01-02 08:45", 50.0, 60.0, 40.0, 55.0)])], ignore_index=True)
    assert atr_sma(longer, 2).iloc[2] == atr.iloc[2]


def _quarter_hours(day: str, start_utc: str, count: int, low=99.0, high=101.0):
    times = pd.date_range(f"{day} {start_utc}", periods=count, freq="15min")
    return [(t, 100.0, high, low, 100.0) for t in times]


def test_range_follows_london_daylight_saving() -> None:
    # Friday 2024-03-29 is GMT (08:00 London = 08:00 UTC); Monday 2024-04-01 is BST (= 07:00 UTC).
    bars = _bars(_quarter_hours("2024-03-29", "06:00", 16) + _quarter_hours("2024-04-01", "06:00", 16))
    bars.loc[bars["time_utc"] == pd.Timestamp("2024-03-29 08:15", tz="UTC"), "high"] = 105.0   # inside GMT range
    bars.loc[bars["time_utc"] == pd.Timestamp("2024-04-01 07:15", tz="UTC"), "high"] = 106.0   # inside BST range
    bars.loc[bars["time_utc"] == pd.Timestamp("2024-04-01 08:15", tz="UTC"), "high"] = 200.0   # 09:15 BST: outside
    r = opening_ranges(bars, "Europe/London", time(8, 0), 60, 15).set_index("day")
    assert r.loc[date(2024, 3, 29), "high"] == 105.0 and r.loc[date(2024, 4, 1), "high"] == 106.0
    assert bool(r["complete"].all())
    assert r.loc[date(2024, 3, 29), "ready_at_utc"] == pd.Timestamp("2024-03-29 09:00", tz="UTC")
    assert r.loc[date(2024, 4, 1), "ready_at_utc"] == pd.Timestamp("2024-04-01 08:00", tz="UTC")


def test_missing_range_bar_marks_the_day_incomplete() -> None:
    bars = _bars(_quarter_hours("2024-01-03", "07:00", 12))
    bars = bars[bars["time_utc"] != pd.Timestamp("2024-01-03 08:30", tz="UTC")].reset_index(drop=True)
    r = opening_ranges(bars, "Europe/London", time(8, 0), 60, 15).iloc[0]
    assert (r["bars_found"], r["bars_expected"], bool(r["complete"])) == (3, 4, False)


def test_invalid_range_settings_are_refused() -> None:
    bars = _bars(_quarter_hours("2024-01-03", "07:00", 4))
    with pytest.raises(ValueError, match="multiple"):
        opening_ranges(bars, "Europe/London", time(8, 0), 50, 15)
    with pytest.raises(ValueError, match="midnight"):
        opening_ranges(bars, "Europe/London", time(23, 30), 30, 15)


def test_local_to_utc_refuses_times_skipped_by_dst() -> None:
    assert local_to_utc(date(2024, 7, 1), time(16, 30), "Europe/London") == pd.Timestamp("2024-07-01 15:30", tz="UTC")
    with pytest.raises(Exception):
        local_to_utc(date(2024, 3, 31), time(1, 30), "Europe/London")  # 01:00-02:00 does not exist that day
