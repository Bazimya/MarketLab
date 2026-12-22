"""Server clock -> UTC conversion, with hand-checked daylight-saving cases."""

from __future__ import annotations

import pandas as pd
import pytest

from marketlab.timeutils import ServerClock, parse_server_timezone, server_to_utc, utc_to_server


def _naive(*values: str) -> pd.Series:
    return pd.Series(pd.to_datetime(list(values)))


def test_parse_plain_iana_zone() -> None:
    assert parse_server_timezone("Europe/London") == ServerClock("Europe/London", 0)


def test_parse_shifted_zone() -> None:
    clock = parse_server_timezone("America/New_York +7h")
    assert clock == ServerClock("America/New_York", 7)
    assert clock.spec == "America/New_York +7h"


def test_etc_gmt_names_are_not_mistaken_for_shifts() -> None:
    # 'Etc/GMT-2' is an IANA zone (UTC+2, sign inverted by convention), not a shift.
    assert parse_server_timezone("Etc/GMT-2") == ServerClock("Etc/GMT-2", 0)


@pytest.mark.parametrize("bad", ["GMT+2", "UTC+3", "Mars/Olympus", "Europe/London +99h", "Europe/London + 2"])
def test_invalid_specs_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_server_timezone(bad)


def test_new_york_plus_7_follows_us_daylight_saving() -> None:
    # Hand check: NY is UTC-5 in January, so NY+7 = UTC+2  -> 10:00 server = 08:00 UTC.
    #             NY is UTC-4 in July,    so NY+7 = UTC+3  -> 10:00 server = 07:00 UTC.
    clock = parse_server_timezone("America/New_York +7h")
    utc, ambiguous, nonexistent = server_to_utc(_naive("2024-01-15 10:00", "2024-07-15 10:00"), clock)
    assert list(utc) == [pd.Timestamp("2024-01-15 08:00", tz="UTC"), pd.Timestamp("2024-07-15 07:00", tz="UTC")]
    assert not ambiguous.any() and not nonexistent.any()


def test_london_summer_time() -> None:
    utc, _, _ = server_to_utc(_naive("2024-07-01 12:00"), ServerClock("Europe/London"))
    assert utc.iloc[0] == pd.Timestamp("2024-07-01 11:00", tz="UTC")


def test_nonexistent_and_ambiguous_times_are_flagged_not_guessed() -> None:
    # London: 2024-03-31 clocks jump 01:00 -> 02:00 (01:30 never happens);
    #         2024-10-27 clocks fall back 02:00 -> 01:00 (01:30 happens twice).
    utc, ambiguous, nonexistent = server_to_utc(
        _naive("2024-03-31 01:30", "2024-10-27 01:30", "2024-10-27 03:00"), ServerClock("Europe/London")
    )
    assert list(nonexistent) == [True, False, False]
    assert list(ambiguous) == [False, True, False]
    assert utc.iloc[:2].isna().all()
    assert utc.iloc[2] == pd.Timestamp("2024-10-27 03:00", tz="UTC")


def test_round_trip_utc_to_server() -> None:
    clock = parse_server_timezone("America/New_York +7h")
    server = _naive("2024-01-15 10:00", "2024-07-15 10:00")
    utc, _, _ = server_to_utc(server, clock)
    assert list(utc_to_server(utc, clock)) == list(server)
