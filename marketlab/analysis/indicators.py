"""Price indicators used by approved strategies. Only what an approved strategy needs.

No look-ahead: every value at row i uses rows <= i only. Rows are taken in order as they are,
so a time gap simply means the previous row is an earlier bar. Nothing is filled in.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def true_range(bars: pd.DataFrame) -> pd.Series:
    """True range = the largest of: high - low, |high - previous close|, |low - previous close|.

    The first row has no previous close, so its true range is NaN (unknown, not guessed).
    """
    prev_close = bars["close"].shift(1)
    ranges = pd.concat(
        [bars["high"] - bars["low"], (bars["high"] - prev_close).abs(), (bars["low"] - prev_close).abs()], axis=1
    )
    tr = ranges.max(axis=1, skipna=False)
    return tr.where(prev_close.notna(), np.nan)


def atr_sma(bars: pd.DataFrame, period: int) -> pd.Series:
    """Average true range as the simple mean of the last `period` true ranges.

    NaN until `period` true ranges exist (so the first value appears at row `period`).
    """
    if period < 1:
        raise ValueError("ATR period must be at least 1")
    return true_range(bars).rolling(window=period, min_periods=period).mean()
