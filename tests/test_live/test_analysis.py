"""Live market analysis: joining history and live bars, the snapshot (hand-checked, no look-ahead), and the
research context for today's conditions."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlab.live import analysis as an


def _daily_bars(closes, start="2024-01-01") -> pd.DataFrame:
    """One bar per calendar day at 12:00 UTC, so each daily bar equals that bar (as in test_conditions)."""
    t = pd.date_range(f"{start} 12:00", periods=len(closes), freq="1D", tz="UTC")
    c = np.array(closes, dtype=float)
    return pd.DataFrame({"time_utc": t, "open": c, "high": c + 0.5, "low": c - 0.5, "close": c})


def _bars(times, price) -> pd.DataFrame:
    t = pd.to_datetime(times, utc=True)
    return pd.DataFrame({"time_utc": t, "open": price, "high": price + 1, "low": price - 1, "close": price})


# --- joining research and live bars ----------------------------------------------------------------------------------


def test_live_bars_continue_the_history_and_a_gap_is_reported_not_filled() -> None:
    research = _bars(["2026-12-23 18:15", "2026-12-23 18:30", "2026-12-23 18:45"], 2000.0)
    live = _bars(["2026-12-23 18:30", "2026-12-23 18:45", "2026-12-24 09:00", "2026-12-24 09:15"], 2050.0)
    joined = an.combine_bars(research, live)
    assert joined.bars["source"].tolist() == ["research"] * 3 + ["live"] * 2       # overlap: research copy kept
    assert joined.bars["close"].tolist()[:3] == [2000.0] * 3
    assert joined.live_bars_used == 2
    assert (joined.gap_start, joined.gap_end) == (pd.Timestamp("2026-12-23 19:00", tz="UTC"),
                                                  pd.Timestamp("2026-12-24 08:45", tz="UTC"))
    assert len(joined.bars) == 5                                                    # nothing invented in the gap
    seamless = an.combine_bars(research, _bars(["2026-12-23 19:00"], 2001.0))
    assert seamless.gap_start is None and seamless.live_bars_used == 1
    assert an.combine_bars(research, live.iloc[0:0]).live_bars_used == 0
    untyped = an.combine_bars(research, pd.DataFrame(columns=an.PRICE_COLUMNS))      # no live database yet
    assert untyped.live_bars_used == 0 and str(untyped.bars["time_utc"].dtype).startswith("datetime64")


# --- the snapshot -------------------------------------------------------------------------------------------------------


NOW = pd.Timestamp("2024-01-25 14:00", tz="UTC")


def test_snapshot_by_hand() -> None:
    # Daily closes 1..30 from 1 Jan. A New York day ends 17:00 = 22:00 UTC in January, so at 25 Jan 14:00 UTC
    # the last completed day is 24 Jan (close 24). Average of closes 5..24 = 14.5; TR = 1.5 every day so
    # ATR(14) = 1.5; strength = (24 - 14.5) / 1.5 = 6.333. Today (25 Jan) so far: one bar, 25 +/- 0.5.
    s = an.snapshot(_daily_bars(range(1, 31)), now=NOW)
    assert s.day_end == pd.Timestamp("2024-01-24 22:00", tz="UTC") and s.day_close == 24
    assert s.average == pytest.approx(14.5) and s.atr == pytest.approx(1.5)
    assert s.trend_strength == pytest.approx(9.5 / 1.5)
    assert (s.today_open, s.today_high, s.today_low, s.today_bars) == (25, 25.5, 24.5, 1)
    assert s.last_price == 25 and s.today_range_vs_atr == pytest.approx(1 / 1.5)
    assert s.trend_text == "Strong uptrend" and s.trend_label("long") == "With a strong trend"
    assert s.trend_label("short") == "Against a strong trend"
    assert s.volatility_label == "Not enough history"                        # 60 days of ATR needed
    assert (s.weekday, s.hour) == ("Thursday", "14:00")
    assert any("6.33 typical daily moves above" in line for line in an.describe(s))


def test_snapshot_uses_no_future_bar_and_never_the_unfinished_day_for_the_trend() -> None:
    bars = _daily_bars(range(1, 31))
    base = an.snapshot(bars, now=NOW)
    future = bars.copy()
    future.loc[future["time_utc"] > NOW, ["open", "high", "low", "close"]] = 1.0     # later prices collapse
    assert an.snapshot(future, now=NOW) == base
    crashed_today = bars.copy()
    today = crashed_today["time_utc"] == pd.Timestamp("2024-01-25 12:00", tz="UTC")
    crashed_today.loc[today, ["low", "close"]] = -100.0, -99.5                        # unfinished day only
    s = an.snapshot(crashed_today, now=NOW)
    assert s.trend_strength == base.trend_strength and s.atr == base.atr              # trend: completed days only
    assert s.today_low == -100.0 and s.last_price == -99.5                            # "today so far" does see it


def test_a_bar_still_forming_at_that_moment_is_not_used() -> None:
    bars = _daily_bars(range(1, 31))
    s = an.snapshot(bars, now=pd.Timestamp("2024-01-25 12:10", tz="UTC"))           # the 12:00 bar ends 12:15
    assert s.today_bars == 0 and s.last_price == 24


def test_snapshot_needs_bars() -> None:
    with pytest.raises(ValueError, match="no price bars"):
        an.snapshot(_daily_bars([]))


# --- research context ----------------------------------------------------------------------------------------------------


def test_research_context_counts_like_for_like_trades() -> None:
    s = an.snapshot(_daily_bars(range(1, 31)), now=NOW)
    rows = []
    for direction, label, r in (("long", "With a strong trend", 1.0), ("long", "With a strong trend", -0.5),
                                ("short", "With a strong trend", 2.0),                       # a short in a downtrend
                                ("short", "Against a strong trend", -1.0)):
        rows.append({"direction": direction, "trend_alignment": label, "volatility": "Normal volatility",
                     "weekday": "Thursday", "entry_hour": "14:00", "r_multiple": r, "net_pnl": r * 10})
    table = {(r["condition"], r["note"]): r for r in an.research_context(pd.DataFrame(rows), s, "MLH-2")}
    buying = table[("Trend at entry", "if buying now")]
    assert (buying["now"], buying["trades"], buying["mean_r"]) == ("With a strong trend", 2, pytest.approx(0.25))
    selling = table[("Trend at entry", "if selling now")]
    assert (selling["now"], selling["trades"], selling["mean_r"]) == ("Against a strong trend", 1, -1.0)
    assert table[("Weekday", "")]["trades"] == 4 and not table[("Weekday", "")]["enough"]
    assert table[("Volatility at entry", "")]["trades"] == 0                 # "Not enough history" now: none alike
    assert an.research_context(pd.DataFrame(), s, "MLH-2") == []


@pytest.mark.parametrize("strength, text, long_label", [
    (0.4, "Mild uptrend", "With a mild trend"),
    (-0.4, "Mild downtrend", "Against a mild trend"),
    (-1.2, "Strong downtrend", "Against a strong trend"),
    (1.0, "Strong uptrend", "With a strong trend"),                 # exactly 1 ATR counts as strong
    (None, "Not enough history for a trend yet", "No trend data yet"),
])
def test_trend_words(strength, text, long_label) -> None:
    s = an.Snapshot(as_of=NOW, last_price=1.0, day_end=None, day_close=None, average=None, atr=None,
                    trend_strength=strength, vol_percentile=None, today_open=None, today_high=None, today_low=None,
                    today_bars=0, weekday="Monday", hour="08:00")
    assert s.trend_text == text and s.trend_label("long") == long_label
