"""Live market analysis (stage 5): today's gold market described in the research's own terms.

What this file does
-------------------
1. `combine_bars()` continues the imported research history with live bars from the MT5 feed. Where both
   have a bar, the research copy is used (the agreement check shows they match). A gap between them is
   reported, never filled.
2. `snapshot()` describes the market at one moment with EXACTLY the Stage 1 definitions
   (marketlab/research/conditions.py), from daily bars complete by then:
     trend      (last daily close - 20-day average) / daily ATR(14); "strong" at 1 ATR or more
     volatility today's ATR(14) against the previous 250 days, in thirds
     clock      weekday and hour on the London clock
   plus "today so far" (the unfinished day: its open, range and last price), labelled as unfinished and never
   used for the trend or volatility.
3. `research_context()` answers "how did each strategy's past trades do in conditions like these?" from the
   recorded development-period trades, with trade counts and 95% ranges, so thin evidence looks thin.

Nothing here is a signal or advice: detecting trade opportunities is stage 6, and it must use only LIVE data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import numpy as np
import pandas as pd

from marketlab.analysis.daily import build_daily_bars
from marketlab.research import conditions

LONDON = "Europe/London"
BAR = pd.Timedelta(minutes=15)
PRICE_COLUMNS = ["time_utc", "open", "high", "low", "close"]


# --- one continuous price history -------------------------------------------------------------------------------------


@dataclass
class Combined:
    bars: pd.DataFrame                       # time_utc, open, high, low, close, source ("research" or "live")
    research_end: Optional[pd.Timestamp]     # start of the last research bar
    live_bars_used: int
    gap_start: Optional[pd.Timestamp]        # first missing bar between research and live (None: no gap)
    gap_end: Optional[pd.Timestamp]          # last missing bar


def combine_bars(research: pd.DataFrame, live: pd.DataFrame) -> Combined:
    research = research[PRICE_COLUMNS].assign(source="research")
    end = research["time_utc"].max() if not research.empty else None
    # An empty live table may carry no column types; joining it would turn the times into plain objects.
    extra = live[PRICE_COLUMNS] if not live.empty else research.iloc[0:0][PRICE_COLUMNS]
    if end is not None:
        extra = extra[extra["time_utc"] > end]
    extra = extra.assign(source="live")
    bars = pd.concat([research, extra], ignore_index=True).sort_values("time_utc").reset_index(drop=True)
    gap_start = gap_end = None
    if end is not None and not extra.empty:
        first_live = extra["time_utc"].min()
        if first_live - end > BAR:
            gap_start, gap_end = end + BAR, first_live - BAR
    return Combined(bars, end, int(len(extra)), gap_start, gap_end)


# --- the market at one moment ---------------------------------------------------------------------------------------------


@dataclass
class Snapshot:
    as_of: pd.Timestamp                      # the moment described (end of the newest bar used)
    last_price: float
    day_end: Optional[pd.Timestamp]          # end of the last COMPLETED day the trend/volatility use
    day_close: Optional[float]
    average: Optional[float]                 # 20-day average close
    atr: Optional[float]                     # daily ATR(14)
    trend_strength: Optional[float]          # (close - average) / ATR
    vol_percentile: Optional[float]
    today_open: Optional[float]
    today_high: Optional[float]
    today_low: Optional[float]
    today_bars: int
    weekday: str
    hour: str

    @property
    def trend_direction(self) -> str:
        if self.trend_strength is None:
            return "unknown"
        return "up" if self.trend_strength > 0 else "down" if self.trend_strength < 0 else "flat"

    @property
    def trend_text(self) -> str:
        if self.trend_strength is None:
            return "Not enough history for a trend yet"
        size = "Strong" if abs(self.trend_strength) >= conditions.STRONG_TREND else "Mild"
        return f"{size} {self.trend_direction}trend" if self.trend_direction != "flat" else "No trend"

    def trend_label(self, direction: str) -> str:
        """The Stage 1 label a trade in `direction` taken now would get."""
        return conditions._trend_label(np.nan if self.trend_strength is None else self.trend_strength, direction)

    @property
    def volatility_label(self) -> str:
        return conditions._vol_label(np.nan if self.vol_percentile is None else self.vol_percentile)

    @property
    def today_range_vs_atr(self) -> Optional[float]:
        if self.today_high is None or self.atr in (None, 0):
            return None
        return (self.today_high - self.today_low) / self.atr


def _num(x: Any) -> Optional[float]:
    return None if x is None or pd.isna(x) else float(x)


def snapshot(bars: pd.DataFrame, now: Optional[pd.Timestamp] = None) -> Snapshot:
    """The market as known at `now` (default: the end of the newest bar). Bars after `now` are ignored."""
    if bars.empty:
        raise ValueError("no price bars to analyse")
    newest_end = bars["time_utc"].max() + BAR
    as_of = min(pd.Timestamp(now), newest_end) if now is not None else newest_end
    known = bars[bars["time_utc"] + BAR <= as_of]                # only bars complete at that moment
    if known.empty:
        raise ValueError("no completed bar before that moment")
    context = conditions.daily_context(known)
    done = context[pd.to_datetime(context["end_utc"], utc=True) <= as_of]
    day = done.iloc[-1] if not done.empty else None
    day_end = pd.Timestamp(day["end_utc"]) if day is not None else None
    today = known[known["time_utc"] >= day_end] if day_end is not None else known
    local = as_of.tz_convert(LONDON)
    return Snapshot(
        as_of=as_of, last_price=float(known["close"].iloc[-1]),
        day_end=day_end, day_close=_num(day["close"]) if day is not None else None,
        average=_num(day["average"]) if day is not None else None, atr=_num(day["atr"]) if day is not None else None,
        trend_strength=_num(day["trend_strength"]) if day is not None else None,
        vol_percentile=_num(day["vol_percentile"]) if day is not None else None,
        today_open=float(today["open"].iloc[0]) if not today.empty else None,
        today_high=float(today["high"].max()) if not today.empty else None,
        today_low=float(today["low"].min()) if not today.empty else None,
        today_bars=int(len(today)), weekday=local.day_name(), hour=local.strftime("%H:00"),
    )


def describe(s: Snapshot) -> list[str]:
    """Plain-English sentences; every number comes from the snapshot."""
    lines = []
    if s.trend_strength is not None and s.average is not None and s.atr is not None:
        side = "above" if s.trend_strength >= 0 else "below"
        lines.append(f"{s.trend_text}: the last completed daily close ({s.day_close:.2f}) is "
                     f"{abs(s.trend_strength):.2f} typical daily moves {side} its 20-day average ({s.average:.2f}).")
    else:
        lines.append("There is not enough daily history yet to measure the trend.")
    if s.vol_percentile is not None:
        lines.append(f"{s.volatility_label}: a typical day moves {s.atr:.2f} USD (ATR 14), more than on "
                     f"{s.vol_percentile:.0%} of the previous 250 days.")
    if s.today_range_vs_atr is not None:
        lines.append(f"Today so far (unfinished, {s.today_bars} bars): range {s.today_high - s.today_low:.2f} USD, "
                     f"{s.today_range_vs_atr:.2f} of a typical day; last price {s.last_price:.2f}.")
    return lines


# --- what the research says about conditions like these ---------------------------------------------------------------------


def research_context(labelled: pd.DataFrame, s: Snapshot, strategy: str) -> list[dict[str, Any]]:
    """Per condition that applies now, the strategy's recorded trades in that condition (development period)."""
    if labelled is None or labelled.empty:
        return []
    now_values = [("trend_alignment", s.trend_label("long"), "if buying now"),
                  ("trend_alignment", s.trend_label("short"), "if selling now"),
                  ("volatility", s.volatility_label, ""),
                  ("weekday", s.weekday, ""),
                  ("entry_hour", s.hour, "")]
    rows = []
    for feature, value, note in now_values:
        part = labelled[labelled[feature] == value]
        if feature == "trend_alignment":
            part = part[part["direction"] == ("long" if note == "if buying now" else "short")]
        stats = conditions._stats(part)
        rows.append({"strategy": strategy, "condition": conditions.FEATURES[feature], "now": value, "note": note,
                     "trades": stats["trades"], "win_rate": stats["win_rate"], "mean_r": stats["mean_r"],
                     "ci_low": stats["ci_low"], "ci_high": stats["ci_high"],
                     "enough": stats["trades"] >= conditions.MIN_TRADES})
    return rows


def daily_chart_data(bars: pd.DataFrame, days: int = 90) -> pd.DataFrame:
    """Completed and unfinished daily bars with the 20-day average, for the last `days` days (for charts)."""
    daily = build_daily_bars(bars[PRICE_COLUMNS])
    daily["average"] = daily["close"].rolling(conditions.TREND_DAYS, min_periods=conditions.TREND_DAYS).mean()
    return daily.tail(days)
