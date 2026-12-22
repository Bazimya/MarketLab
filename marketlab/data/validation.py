"""Check bar data for problems. Problems are FLAGGED, never deleted or repaired (CLAUDE.md Rule 2).

What this file does
-------------------
`validate_bars()` runs every check from CLAUDE.md §10 and returns a ValidationReport:

- per-row flags: for each check, a True/False array saying which rows have that problem;
- a list of Issues (check name, severity, count, explanation, example lines);
- a table of time gaps.

Severity means:
- error:   the row can't be trusted as a candle (e.g. high below low). Resampling
           skips error rows and counts them in the manifest;
- warning: suspicious but possibly genuine (e.g. a huge move). Kept everywhere, flagged;
- info:    a fact about the dataset worth knowing (e.g. no spread column).

Weekends: gold doesn't trade on Saturdays, so any Saturday bar (in the clock being
checked) is a warning. Sunday bars are normal for gold and aren't flagged. A time gap
that spans a Saturday is reported as a weekend gap (info). Any other gap is a warning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import numpy as np
import pandas as pd

from marketlab.data.formats import timeframe_delta

Severity = Literal["error", "warning", "info"]

CHECKS: dict[str, tuple[Severity, str]] = {
    "missing_timestamp": ("error", "row has no timestamp"),
    "unparseable_timestamp": ("error", "timestamp text doesn't match the configured format"),
    "unparseable_number": ("error", "a numeric cell contains text that isn't a number"),
    "nonexistent_local_time": ("error", "server time doesn't exist (daylight-saving clock jump); no UTC time assigned"),
    "ambiguous_local_time": ("error", "server time happens twice (daylight-saving fall-back); no UTC time assigned"),
    "unsorted": ("error", "timestamp is earlier than the previous row's"),
    "duplicate_conflicting": ("error", "same timestamp appears more than once with different values"),
    "duplicate_identical": ("warning", "same timestamp appears more than once with identical values"),
    "missing_price": ("error", "one or more of open/high/low/close is missing"),
    "non_positive_price": ("error", "a price is zero or negative"),
    "invalid_ohlc": ("error", "OHLC values are impossible (high < low, or open/close outside high-low)"),
    "negative_volume": ("error", "tick volume or volume is negative"),
    "negative_spread": ("error", "spread is negative"),
    "missing_volume": ("warning", "volume value is missing in a file that otherwise has volumes"),
    "zero_tick_volume": ("warning", "tick volume is zero (a bar with no recorded price updates)"),
    "misaligned_timestamp": ("error", "timestamp isn't on a boundary of the stated timeframe"),
    "saturday_record": ("warning", "bar on a Saturday, when gold doesn't normally trade"),
    "after_gap": ("warning", "first bar after a non-weekend gap in the data"),
    "outlier_return": ("warning", "close-to-close move is extreme compared with typical moves"),
    "outlier_range": ("warning", "high-low range is extreme compared with typical ranges"),
}


@dataclass
class Issue:
    check: str
    severity: Severity
    count: int
    message: str
    examples: list[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    clock: str
    timeframe: str
    row_count: int
    first_time: Optional[str]
    last_time: Optional[str]
    issues: list[Issue]
    gaps: list[dict[str, Any]]
    row_flags: dict[str, np.ndarray]

    def count(self, check: str) -> int:
        return int(self.row_flags[check].sum()) if check in self.row_flags else 0

    def has_errors(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    def error_mask(self) -> np.ndarray:
        mask = np.zeros(self.row_count, dtype=bool)
        for check, flags in self.row_flags.items():
            if CHECKS[check][0] == "error":
                mask |= flags
        return mask

    def flag_column(self) -> np.ndarray:
        """One text value per row listing its flags, e.g. 'invalid_ohlc;after_gap;' ('' if clean)."""
        column = np.full(self.row_count, "", dtype=object)
        for check in CHECKS:  # fixed order, so output is deterministic
            if check in self.row_flags:
                mask = self.row_flags[check]
                column[mask] = column[mask] + check + ";"
        return column

    def to_dict(self) -> dict[str, Any]:
        return {
            "clock": self.clock,
            "timeframe": self.timeframe,
            "row_count": self.row_count,
            "first_time": self.first_time,
            "last_time": self.last_time,
            "rows_with_errors": int(self.error_mask().sum()),
            "issues": [issue.__dict__ for issue in self.issues],
            "gaps": self.gaps,
        }

    def summary_text(self) -> str:
        lines = [
            f"Rows: {self.row_count}   Timeframe: {self.timeframe}   Clock checked: {self.clock}",
            f"First: {self.first_time}   Last: {self.last_time}",
            f"Rows with errors: {int(self.error_mask().sum())}",
        ]
        if not self.issues:
            lines.append("No issues found.")
        for issue in self.issues:
            lines.append(f"  [{issue.severity.upper():7}] {issue.check}: {issue.count} - {issue.message}")
            for example in issue.examples:
                lines.append(f"              e.g. {example}")
        return "\n".join(lines)


def _robust_z(values: pd.Series) -> Optional[pd.Series]:
    """Distance from the median in robust standard deviations (median absolute deviation)."""
    median = values.median()
    mad = (values - median).abs().median()
    if not np.isfinite(mad) or mad == 0:
        return None
    return (values - median).abs() / (1.4826 * mad)


def _format_time(value: Any) -> Optional[str]:
    return None if pd.isna(value) else pd.Timestamp(value).isoformat()


def validate_bars(
    bars: pd.DataFrame,
    timeframe: str,
    *,
    time_column: str,
    clock_label: str,
    outlier_threshold: float = 10.0,
    initial_flags: Optional[dict[str, np.ndarray]] = None,
) -> ValidationReport:
    n = len(bars)
    step = timeframe_delta(timeframe)
    flags: dict[str, np.ndarray] = {}

    def add(check: str, mask: Any) -> None:
        mask = np.asarray(mask, dtype=bool)
        if mask.any():
            flags[check] = flags.get(check, np.zeros(n, dtype=bool)) | mask

    for check, mask in (initial_flags or {}).items():
        add(check, mask)

    times = bars[time_column]
    has_time = times.notna()

    # Order and duplicates
    add("unsorted", (times.diff() < pd.Timedelta(0)).to_numpy())
    duplicated_time = times.duplicated(keep=False) & has_time
    if duplicated_time.any():
        value_columns = [c for c in ("open", "high", "low", "close", "tick_volume", "volume", "spread") if c in bars]
        identical = bars.duplicated(subset=[time_column] + value_columns, keep=False) & has_time
        add("duplicate_identical", duplicated_time & identical)
        add("duplicate_conflicting", duplicated_time & ~identical)

    # Prices
    o, h, l, c = (bars[col] for col in ("open", "high", "low", "close"))
    prices = bars[["open", "high", "low", "close"]]
    add("missing_price", prices.isna().any(axis=1))
    add("non_positive_price", (prices <= 0).any(axis=1))
    add("invalid_ohlc", (h < l) | (h < np.maximum(o, c)) | (l > np.minimum(o, c)))

    # Volumes and spread
    absent = set(bars.attrs.get("absent_columns", []))
    for column in ("tick_volume", "volume"):
        if column in absent:
            continue
        values = bars[column]
        add("negative_volume", values < 0)
        if values.notna().any():
            add("missing_volume", values.isna() & has_time)
    if "tick_volume" not in absent:
        add("zero_tick_volume", bars["tick_volume"] == 0)
    if "spread" not in absent:
        add("negative_spread", bars["spread"] < 0)

    # Timestamps: alignment and weekends
    add("misaligned_timestamp", has_time & (times != times.dt.floor(step)))
    add("saturday_record", has_time & (times.dt.day_of_week == 5))

    # Gaps, measured between consecutive distinct timestamps
    gaps: list[dict[str, Any]] = []
    ordered = times[has_time].sort_values()
    distinct = ordered[~ordered.duplicated()]
    previous = distinct.shift(1)
    jump = distinct - previous
    after_gap = np.zeros(n, dtype=bool)
    for idx in jump[jump > step].index:
        start, end = previous[idx], distinct[idx]
        days = pd.date_range(start.normalize(), end.normalize(), freq="D")
        weekend = bool((days.day_of_week == 5).any())
        gaps.append(
            {
                "last_bar_before": _format_time(start),
                "first_bar_after": _format_time(end),
                "missing_bars_if_continuous": int((end - start) / step) - 1,
                "spans_saturday": weekend,
            }
        )
        if not weekend:
            after_gap[bars.index.get_loc(idx)] = True
    add("after_gap", after_gap)

    # Outliers (only among rows with a valid time and valid positive prices)
    usable = has_time & prices.notna().all(axis=1) & (prices > 0).all(axis=1)
    usable_rows = bars[usable].sort_values(time_column)
    if len(usable_rows) > 2:
        returns = np.log(usable_rows["close"]).diff().dropna()
        z = _robust_z(returns)
        if z is not None:
            add("outlier_return", bars.index.isin(z[z > outlier_threshold].index))
        ranges = (usable_rows["high"] - usable_rows["low"]) / usable_rows["close"]
        z = _robust_z(ranges)
        if z is not None:
            high_side = (ranges > ranges.median()) & (z > outlier_threshold)
            add("outlier_range", bars.index.isin(ranges[high_side].index))

    # Build the issue list
    issues: list[Issue] = []
    lines = bars["source_line"] if "source_line" in bars else pd.Series(np.arange(n) + 1, index=bars.index)
    for check, (severity, message) in CHECKS.items():
        if check not in flags:
            continue
        mask = flags[check]
        examples = [
            f"line {int(line)} ({_format_time(t) or 'no time'})"
            for line, t in zip(lines[mask][:5], times[mask][:5])
        ]
        issues.append(Issue(check, severity, int(mask.sum()), message, examples))

    weekend_gaps = sum(g["spans_saturday"] for g in gaps)
    other_gaps = len(gaps) - weekend_gaps
    if other_gaps:
        examples = [f"{g['last_bar_before']} -> {g['first_bar_after']}" for g in gaps if not g["spans_saturday"]][:5]
        issues.append(Issue("gap", "warning", other_gaps, "time gaps not explained by a weekend", examples))
    if weekend_gaps:
        issues.append(Issue("weekend_gap", "info", weekend_gaps, "time gaps spanning a Saturday"))
    for column, message in (
        ("tick_volume", "file has no tick-volume column"),
        ("volume", "file has no real-volume column"),
        ("spread", "file has no spread column; spreads must come from the cost model"),
    ):
        if column in absent:
            issues.append(Issue(f"{column}_column_absent", "info", 0, message))
    issues.append(
        Issue("no_ask_prices", "info", 0, "bar files hold one price series; ask prices aren't available from them")
    )

    return ValidationReport(
        clock=clock_label,
        timeframe=timeframe,
        row_count=n,
        first_time=_format_time(times.min()) if has_time.any() else None,
        last_time=_format_time(times.max()) if has_time.any() else None,
        issues=issues,
        gaps=gaps,
        row_flags=flags,
    )
