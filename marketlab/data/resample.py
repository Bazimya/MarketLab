"""Build higher-timeframe candles from lower-timeframe ones, without inventing anything.

Rules (CLAUDE.md §10):
- only valid source bars are used. Rows with error flags are skipped and counted, and
  repeated identical duplicates are counted once;
- a target candle exists only if at least one source bar falls inside it, so gaps stay
  gaps and no candle is ever made up;
- each candle records how many source bars built it (`source_bar_count`) and how many a
  gap-free period would have (`expected_source_bars`). `complete` is True only when they match.

Candle boundaries: MT5 draws H4 and D1 candles on the *broker server* clock, so a D1
candle starts at server midnight, not UTC midnight. Pass `clock` to use server-clock
boundaries (needed to compare with MT5's own candles), or None for UTC boundaries.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from marketlab.data.formats import TIMEFRAME_MINUTES, timeframe_delta
from marketlab.timeutils import ServerClock, utc_to_server


def resample_bars(
    bars: pd.DataFrame,
    error_mask: np.ndarray,
    source_timeframe: str,
    target_timeframe: str,
    clock: Optional[ServerClock],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return (candles, info). `bars` must have a UTC `time_utc` column."""
    timeframe_delta(source_timeframe)  # raises ValueError for an unknown name
    target_step = timeframe_delta(target_timeframe)
    source_minutes = TIMEFRAME_MINUTES[source_timeframe]
    target_minutes = TIMEFRAME_MINUTES[target_timeframe]
    if target_minutes <= source_minutes or target_minutes % source_minutes != 0:
        raise ValueError(f"can't build {target_timeframe} from {source_timeframe}: not a larger whole multiple")

    has_time = bars["time_utc"].notna().to_numpy()
    usable = ~error_mask & has_time
    candidates = bars[usable].sort_values("time_utc", kind="stable")
    repeated = candidates.duplicated(subset=["time_utc"], keep="first")
    valid = candidates[~repeated]

    excluded = {
        "error_flagged_rows": int((error_mask).sum()),
        "rows_without_utc_time_not_already_counted": int((~has_time & ~error_mask).sum()),
        "repeated_identical_duplicates": int(repeated.sum()),
    }

    if clock is None:
        bucket = valid["time_utc"].dt.floor(target_step)
    else:
        server = utc_to_server(valid["time_utc"], clock)
        bucket = valid["time_utc"] - (server - server.dt.floor(target_step))

    grouped = valid.groupby(bucket, sort=True)
    candles = pd.DataFrame(
        {
            "open": grouped["open"].first(),
            "high": grouped["high"].max(),
            "low": grouped["low"].min(),
            "close": grouped["close"].last(),
            "tick_volume": grouped["tick_volume"].sum(min_count=1),
            "volume": grouped["volume"].sum(min_count=1),
            "spread_min": grouped["spread"].min(),
            "spread_max": grouped["spread"].max(),
            "source_bar_count": grouped["open"].size(),
        }
    )
    candles.index.name = "time_utc"
    candles = candles.reset_index()
    expected = target_minutes // source_minutes
    candles["expected_source_bars"] = expected
    candles["complete"] = candles["source_bar_count"] == expected

    info = {
        "source_timeframe": source_timeframe,
        "target_timeframe": target_timeframe,
        "boundary_clock": "UTC" if clock is None else f"server ({clock.spec})",
        "source_rows_used": int(len(valid)),
        "excluded": excluded,
        "candles": int(len(candles)),
        "incomplete_candles": int((~candles["complete"]).sum()),
        "aggregation": "open=first, high=max, low=min, close=last, volumes=sum, spread=min and max of source bars",
    }
    return candles, info
