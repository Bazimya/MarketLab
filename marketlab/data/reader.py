"""Read a bar file into a table, following a CsvFormat. Never drops or repairs a row.

What this file does
-------------------
- detects the text encoding from the file's first bytes (UTF-8, or UTF-16, which some
  Windows programs write), so nothing about it is assumed;
- reads every cell as text first, then converts timestamps and numbers itself, so a bad
  value is noticed and flagged instead of silently becoming something else;
- keeps every row, including broken ones, with its original line number (`source_line`),
  so any problem can be traced back to the exact line of the raw file.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from marketlab.data.formats import CsvFormat

PRICE_COLUMNS = ["open", "high", "low", "close"]
OPTIONAL_COLUMNS = ["tick_volume", "volume", "spread"]


class DataFormatError(Exception):
    """The file doesn't match the expected format closely enough to be read at all."""


def detect_encoding(path: Path) -> str:
    head = Path(path).read_bytes()[:4]
    if head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff"):
        return "utf-16"
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    return "utf-8"


def normalize_header(name: str) -> str:
    """'<TICKVOL> ' -> 'TICKVOL'."""
    return str(name).strip().strip("<>").strip().upper()


def read_bars(path: Path, fmt: CsvFormat) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """Return (bars, read_flags).

    bars has columns: source_line, time_server, open, high, low, close, tick_volume, volume, spread.
    read_flags maps a problem name to a True/False array marking the affected rows.
    bars.attrs["encoding"] and bars.attrs["absent_columns"] record what was found.
    """
    path = Path(path)
    encoding = detect_encoding(path)
    try:
        raw = pd.read_csv(path, sep=fmt.delimiter, encoding=encoding, dtype=str, keep_default_na=False)
    except (UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise DataFormatError(f"{path.name} could not be read as delimited text: {exc}") from exc
    raw.columns = [normalize_header(c) for c in raw.columns]

    time_sources = [c for c in (fmt.datetime_column, fmt.date_column, fmt.time_column) if c]
    required = time_sources + [getattr(fmt.columns, c) for c in PRICE_COLUMNS]
    missing = [normalize_header(c) for c in required if normalize_header(c) not in raw.columns]
    if missing:
        raise DataFormatError(
            f"{path.name} is missing required column(s) {missing}; columns found: {list(raw.columns)}"
        )

    bars = pd.DataFrame({"source_line": np.arange(len(raw)) + 2})  # line 1 is the header

    if fmt.datetime_column:
        time_text = raw[normalize_header(fmt.datetime_column)].str.strip()
    else:
        time_text = raw[normalize_header(fmt.date_column)].str.strip()  # type: ignore[arg-type]
        if fmt.time_column:
            time_text = time_text + " " + raw[normalize_header(fmt.time_column)].str.strip()
    bars["time_server"] = pd.to_datetime(time_text, format=fmt.datetime_format, errors="coerce")
    if len(bars) and bars["time_server"].isna().all():
        raise DataFormatError(
            f"none of the {len(bars)} timestamps in {path.name} match the format "
            f"'{fmt.datetime_format}'; first value is {time_text.iloc[0]!r}"
        )

    flags: dict[str, np.ndarray] = {
        "unparseable_timestamp": (bars["time_server"].isna() & time_text.ne("")).to_numpy(),
        "missing_timestamp": time_text.eq("").to_numpy(),
    }

    unparseable_number = np.zeros(len(bars), dtype=bool)
    absent: list[str] = []
    for column in PRICE_COLUMNS + OPTIONAL_COLUMNS:
        source = getattr(fmt.columns, column)
        if source is None or normalize_header(source) not in raw.columns:
            if column in PRICE_COLUMNS:  # already checked above; defensive
                raise DataFormatError(f"price column '{column}' not found")
            bars[column] = np.nan
            absent.append(column)
            continue
        text = raw[normalize_header(source)].str.strip()
        if fmt.decimal == ",":
            text = text.str.replace(",", ".", regex=False)
        numbers = pd.to_numeric(text, errors="coerce")
        unparseable_number |= (numbers.isna() & text.ne("")).to_numpy()
        bars[column] = numbers.astype("float64")
    flags["unparseable_number"] = unparseable_number

    bars.attrs["encoding"] = encoding
    bars.attrs["absent_columns"] = absent
    return bars, flags
