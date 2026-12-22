"""Reading bar files and validating them. Expected results are counted by hand (tests/fixtures/README.md)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketlab.config import PROJECT_ROOT
from marketlab.data.formats import load_data_formats
from marketlab.data.reader import DataFormatError, read_bars
from marketlab.data.validation import validate_bars

FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "mt5_bars_M1_SYNTHETIC.csv"
HEADER = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n"


@pytest.fixture
def mt5():
    return load_data_formats().get("mt5_bars")


def _validate(bars, flags=None, timeframe="M1"):
    return validate_bars(bars, timeframe, time_column="time_server", clock_label="server", initial_flags=flags)


# --- reader ---------------------------------------------------------------------------


def test_reads_every_row_with_line_numbers(mt5) -> None:
    bars, _ = read_bars(FIXTURE, mt5)
    assert len(bars) == 13
    assert list(bars["source_line"][:2]) == [2, 3]
    assert bars["time_server"].iloc[0] == pd.Timestamp("2024-01-12 21:57:00")
    assert bars["close"].iloc[0] == pytest.approx(2040.20)


def test_unparseable_value_is_flagged_not_dropped(mt5) -> None:
    bars, flags = read_bars(FIXTURE, mt5)
    row = bars.index[bars["source_line"] == 10][0]
    assert np.isnan(bars.loc[row, "close"])
    assert flags["unparseable_number"][row] and flags["unparseable_number"].sum() == 1


def test_utf16_file_is_decoded(tmp_path: Path, mt5) -> None:
    path = tmp_path / "utf16.csv"
    path.write_text(HEADER + "2024.01.15\t10:00:00\t1\t2\t0.5\t1.5\t10\t0\t3\n", encoding="utf-16")
    bars, _ = read_bars(path, mt5)
    assert bars.attrs["encoding"] == "utf-16" and bars["high"].iloc[0] == 2.0


def test_comma_decimal_format(tmp_path: Path, mt5) -> None:
    fmt = mt5.model_copy(update={"decimal": ","})
    path = tmp_path / "comma.csv"
    path.write_text(HEADER + "2024.01.15\t10:00:00\t2050,10\t2050,50\t2049,90\t2050,20\t1\t0\t1\n", encoding="utf-8")
    bars, _ = read_bars(path, fmt)
    assert bars["open"].iloc[0] == pytest.approx(2050.10)


def test_missing_required_column_names_what_was_found(tmp_path: Path, mt5) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\n2024.01.15\t10:00:00\t1\t2\t0.5\n", encoding="utf-8")
    with pytest.raises(DataFormatError, match="CLOSE.*columns found"):
        read_bars(path, mt5)


def test_wrong_timestamp_format_is_a_clear_error(tmp_path: Path, mt5) -> None:
    path = tmp_path / "iso.csv"
    path.write_text(HEADER + "2024-01-15\t10:00\t1\t2\t0.5\t1.5\t1\t0\t1\n", encoding="utf-8")
    with pytest.raises(DataFormatError, match="match the format"):
        read_bars(path, mt5)


def test_optional_columns_may_be_absent(tmp_path: Path, mt5) -> None:
    fmt = mt5.model_copy(update={"columns": mt5.columns.model_copy(update={"volume": None, "spread": None})})
    path = tmp_path / "min.csv"
    path.write_text("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\n2024.01.15\t10:00:00\t1\t2\t0.5\t1.5\t9\n")
    bars, _ = read_bars(path, fmt)
    report = _validate(bars)
    assert set(bars.attrs["absent_columns"]) == {"volume", "spread"}
    assert {i.check for i in report.issues} >= {"volume_column_absent", "spread_column_absent"}


# --- validation of the hand-made fixture ----------------------------------------------


def _lines_flagged(bars, report, check):
    return sorted(int(x) for x in bars.loc[report.row_flags.get(check, np.zeros(len(bars), bool)), "source_line"])


def test_fixture_problems_are_found_exactly(mt5) -> None:
    bars, flags = read_bars(FIXTURE, mt5)
    report = _validate(bars, flags)
    expected = {
        "saturday_record": [5],
        "duplicate_identical": [7, 8],
        "invalid_ohlc": [9],
        "unparseable_number": [10],
        "missing_price": [10],
        "after_gap": [11],
        "misaligned_timestamp": [12],
        "zero_tick_volume": [13],
        "negative_spread": [13],
        "unsorted": [14],
    }
    for check, lines in expected.items():
        assert _lines_flagged(bars, report, check) == lines, check
    # nothing else is flagged
    assert set(report.row_flags) == set(expected)
    assert sorted(int(x) for x in bars.loc[report.error_mask(), "source_line"]) == [9, 10, 12, 13, 14]


def test_fixture_gaps(mt5) -> None:
    bars, flags = read_bars(FIXTURE, mt5)
    report = _validate(bars, flags)
    weekend = [g for g in report.gaps if g["spans_saturday"]]
    other = [g for g in report.gaps if not g["spans_saturday"]]
    assert len(weekend) == 2
    assert other == [
        {
            "last_bar_before": "2024-01-15T01:03:00",
            "first_bar_after": "2024-01-15T01:10:00",
            "missing_bars_if_continuous": 6,
            "spans_saturday": False,
        }
    ]


def test_flag_column_lists_problems_per_row(mt5) -> None:
    bars, flags = read_bars(FIXTURE, mt5)
    column = _validate(bars, flags).flag_column()
    assert column[0] == ""  # line 2 is clean
    assert column[11] == "negative_spread;zero_tick_volume;"  # line 13, in the fixed check order


def test_conflicting_duplicates_are_errors() -> None:
    bars = pd.DataFrame(
        {
            "source_line": [2, 3],
            "time_server": pd.to_datetime(["2024-01-15 10:00", "2024-01-15 10:00"]),
            "open": [1.0, 1.0], "high": [2.0, 2.5], "low": [0.5, 0.5], "close": [1.5, 1.5],
            "tick_volume": [1.0, 1.0], "volume": [0.0, 0.0], "spread": [1.0, 1.0],
        }
    )
    report = _validate(bars)
    assert report.count("duplicate_conflicting") == 2 and report.count("duplicate_identical") == 0


def _smooth_series(n: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    close = 2000 + np.cumsum(rng.normal(0, 0.2, n))
    return pd.DataFrame(
        {
            "source_line": np.arange(n) + 2,
            "time_server": pd.date_range("2024-01-15 01:00", periods=n, freq="1min"),
            "open": close, "high": close + 0.3 + rng.random(n) * 0.1, "low": close - 0.3 - rng.random(n) * 0.1,
            "close": close, "tick_volume": 10.0, "volume": 0.0, "spread": 20.0,
        }
    )


def test_clean_data_has_no_errors_or_warnings() -> None:
    report = _validate(_smooth_series())
    assert [i.check for i in report.issues if i.severity != "info"] == []


def test_a_price_spike_is_flagged_as_outlier_but_kept() -> None:
    bars = _smooth_series()
    bars.loc[100, ["open", "high", "low", "close"]] = [2100.0, 2100.5, 2099.5, 2100.0]  # +100 in one minute
    report = _validate(bars)
    assert report.row_flags["outlier_return"][100]
    assert len(bars) == 200 and not report.error_mask()[100]  # flagged as a warning, not removed
