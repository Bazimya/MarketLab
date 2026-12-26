"""Live market intelligence (Priority 3): the gold market across several timeframes, in plain English.

What this file does
-------------------
1. `market_hours()` learns WHEN the market is normally open from the imported history itself (the share of recent
   weeks with a bar in each hour of the New York week), so "the market is closed" is a statement about the broker's
   own data, not an assumed schedule. `market_status()` uses it to say LIVE, MARKET CLOSED, NO PRICES, STALE or
   NO FEED, and when the market usually reopens. "Prices moving" is judged from when the bid or ask last changed.
2. `timeframe_bars()` builds H1 and H4 bars (on the broker-server clock, as MT5 draws them) and D1 bars (the research
   trading day, ending 17:00 New York) from FINISHED M15 bars only. A higher-timeframe bar with missing M15 bars is
   kept and marked incomplete; the bar still forming is marked unfinished. Nothing is filled in.
3. Per timeframe, from finished bars only:
     direction   (last close - 20-bar average) / ATR(14); "strong" at 1 ATR or more (the Stage 1 daily definition)
     volatility  ATR(14) against the previous 250 bars, in thirds
     structure   the last two CONFIRMED swing highs and lows (higher highs and higher lows = up, and so on)
   A swing high is a bar whose high is above the highs of the SWING_BARS bars on each side. It can only be known once
   the SWING_BARS later bars have finished, so every swing carries `confirmed_at` and is used only after it.
4. `levels()` lists support and resistance from data that existed at the moment: the previous finished day's and
   week's high and low, and confirmed H1/H4 swing points.
5. `classify()` names the market condition with fixed, stated rules. It is a DESCRIPTION; it has not been tested as a
   predictor and is not a trade signal.

Nothing here invents prices or opportunities; trade opportunities come only from approved strategies
(marketlab/live/opportunities.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from marketlab.analysis.daily import build_daily_bars
from marketlab.analysis.indicators import atr_sma
from marketlab.analysis.opening_range import minutes_of_day, parse_hhmm
from marketlab.data.resample import resample_bars
from marketlab.research import conditions
from marketlab.strategies.templates import SESSIONS
from marketlab.timeutils import ServerClock

NEW_YORK = "America/New_York"
LONDON = "Europe/London"
BAR = pd.Timedelta(minutes=15)
TIMEFRAMES = ("M15", "H1", "H4", "D1")
STEP = {"M15": BAR, "H1": pd.Timedelta(hours=1), "H4": pd.Timedelta(hours=4)}
AVERAGE_BARS = 20             # the moving average the direction is measured from
ATR_BARS = 14
VOL_LOOKBACK = 250            # bars the current ATR is compared with
SWING_BARS = 2                # bars on each side of a swing point (so it is confirmed 2 bars later)
HOURS_WEEKS = 26              # recent weeks used to learn the market's usual hours
OPEN_SHARE = 0.5              # an hour of the week counts as "usually open" if at least half those weeks had a bar
QUIET_SECONDS = 300           # MT5 connected but bid and ask unchanged for this long = no prices are moving
VOLATILE_PERCENTILE = 0.9     # H1 ATR above 90% of the previous 250 hours = "volatile"
RANGE_STRENGTH = 0.5          # |H4 direction| below half an ATR = "no clear direction"
SESSION_LABELS = {"asia": "Asian session", "london": "London session", "new_york": "New York session"}


# --- when the market is normally open ---------------------------------------------------------------------------------


@dataclass
class MarketHours:
    share: pd.Series              # index: hour of the New York week (0 = Monday 00:00 New York), value: share of weeks
    weeks: int                    # weeks the shares were measured over
    since: Optional[pd.Timestamp]
    until: Optional[pd.Timestamp]

    def usually_open(self, moment: pd.Timestamp) -> Optional[bool]:
        if self.weeks == 0:
            return None
        return bool(self.share.get(_week_hour(moment), 0.0) >= OPEN_SHARE)

    def next_open(self, moment: pd.Timestamp) -> Optional[pd.Timestamp]:
        """Start of the next hour (after `moment`) that is usually open, within a week; None if none."""
        if self.weeks == 0:
            return None
        start = moment.tz_convert(NEW_YORK).floor("h")
        for k in range(1, 24 * 7 + 1):
            t = start + pd.Timedelta(hours=k)
            if self.share.get(_week_hour(t), 0.0) >= OPEN_SHARE:
                return t.tz_convert("UTC")
        return None


def _week_hour(moment: pd.Timestamp) -> int:
    local = pd.Timestamp(moment).tz_convert(NEW_YORK)
    return local.day_of_week * 24 + local.hour


def market_hours(bars: pd.DataFrame, weeks: int = HOURS_WEEKS) -> MarketHours:
    """Learn the usual open hours from the last `weeks` whole weeks of bars (finished weeks only)."""
    if bars.empty:
        return MarketHours(pd.Series(dtype=float), 0, None, None)
    local = bars["time_utc"].dt.tz_convert(NEW_YORK)
    week_start = (local.dt.tz_localize(None).dt.normalize()
                  - pd.to_timedelta(local.dt.day_of_week, unit="D"))
    last_full = week_start.max()                        # the newest week may be unfinished: leave it out
    keep = (week_start < last_full) & (week_start >= last_full - pd.Timedelta(weeks=weeks))
    if not keep.any():
        return MarketHours(pd.Series(dtype=float), 0, None, None)
    slots = pd.DataFrame({"week": week_start[keep], "hour": (local.dt.day_of_week * 24 + local.dt.hour)[keep]})
    n_weeks = slots["week"].nunique()
    share = slots.drop_duplicates().groupby("hour").size() / n_weeks
    used = bars["time_utc"][keep]
    return MarketHours(share, int(n_weeks), used.min(), used.max())


@dataclass
class MarketStatus:
    state: str                    # LIVE, MARKET CLOSED, NO PRICES, STALE or NO FEED
    headline: str
    detail: str
    usually_open: Optional[bool]
    reopens: Optional[pd.Timestamp] = None

    @property
    def live(self) -> bool:
        return self.state == "LIVE"


def market_status(feed_state: str, feed_age_seconds: Optional[float], price_changed: Optional[pd.Timestamp],
                  hours: MarketHours, now: pd.Timestamp) -> MarketStatus:
    """Combine the feed's freshness, when the price last changed and the usual hours into one plain statement."""
    now = pd.Timestamp(now)
    is_open = hours.usually_open(now)
    reopens = hours.next_open(now) if is_open is False else None
    when = f" It usually reopens {_when(reopens)}." if reopens is not None else ""
    if feed_state == "NO FEED":
        return MarketStatus("NO FEED", "No live feed", "No data has arrived from MT5 yet." + when, is_open, reopens)
    messages_fresh = feed_state == "LIVE"
    quote_age = (now - price_changed).total_seconds() if price_changed is not None else None
    prices_moving = quote_age is not None and quote_age <= QUIET_SECONDS
    if messages_fresh and prices_moving:
        return MarketStatus("LIVE", "Live", f"MT5 is sending prices; the price last changed {_ago(quote_age)} ago.",
                            is_open)
    if is_open is False:
        feed = ("MT5 is connected and waiting." if messages_fresh
                else "MT5 is not sending either, which is fine while the market is closed.")
        return MarketStatus("MARKET CLOSED", "Market closed",
                            "In the broker's own history there are normally no prices at this hour (weekend or daily "
                            f"break).{when} {feed}", False, reopens)
    if messages_fresh:
        last = f"for {_ago(quote_age)}" if quote_age is not None else "at all"
        return MarketStatus("NO PRICES", "Connected, but prices are not moving",
                            f"MT5 is connected but the price has not changed {last}, at an hour the market is "
                            "normally open. This can be a holiday or a pause at the broker; nothing live is shown "
                            "until prices move again.", is_open)
    age = f" The last update arrived {_ago(feed_age_seconds)} ago." if feed_age_seconds is not None else ""
    return MarketStatus("STALE", "Feed stale",
                        "The market is normally open now, but MT5 has stopped sending." + age
                        + " Is the Mac awake, MT5 open and the script running?", is_open)


def _ago(seconds: Optional[float]) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    if seconds < 172800:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} days"


def _when(t: pd.Timestamp) -> str:
    ny = t.tz_convert(NEW_YORK)
    return f"{ny:%A %H:%M} New York ({t.tz_convert('UTC'):%a %H:%M} UTC)"


# --- bars on several timeframes ---------------------------------------------------------------------------------------


def finished(m15: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """M15 bars that had closed by `as_of`."""
    return m15[m15["time_utc"] + BAR <= as_of].reset_index(drop=True)


def timeframe_bars(m15: pd.DataFrame, timeframe: str, clock: ServerClock, as_of: pd.Timestamp) -> pd.DataFrame:
    """Bars of `timeframe` from the M15 bars finished by `as_of`, with columns time_utc, end_utc, open, high, low,
    close, source_bars, expected_bars (NaN for D1: the trading day has no fixed bar count), complete, finished."""
    done = finished(m15, as_of)
    cols = ["time_utc", "end_utc", "open", "high", "low", "close", "source_bars", "expected_bars", "complete",
            "finished"]
    if done.empty:
        return pd.DataFrame(columns=cols)
    if timeframe == "M15":
        out = done[["time_utc", "open", "high", "low", "close"]].assign(
            end_utc=done["time_utc"] + BAR, source_bars=1, expected_bars=1.0, complete=True)
    elif timeframe in ("H1", "H4"):
        src = done[["time_utc", "open", "high", "low", "close"]].assign(tick_volume=np.nan, volume=np.nan,
                                                                        spread=np.nan)
        candles, _ = resample_bars(src, np.zeros(len(src), dtype=bool), "M15", timeframe, clock)
        out = candles.rename(columns={"source_bar_count": "source_bars", "expected_source_bars": "expected_bars"})
        out["end_utc"] = out["time_utc"] + STEP[timeframe]
        out["expected_bars"] = out["expected_bars"].astype(float)
    elif timeframe == "D1":
        daily = build_daily_bars(done[["time_utc", "open", "high", "low", "close"]])
        first = done.groupby(daily_label(done["time_utc"]))["time_utc"].min()
        out = daily.rename(columns={"bars": "source_bars"})
        out["time_utc"] = first.reindex(daily["day"]).to_numpy()
        out["end_utc"] = pd.to_datetime(out["end_utc"], utc=True)
        out["expected_bars"] = np.nan
        out["complete"] = True
    else:
        raise ValueError(f"unknown timeframe {timeframe!r}")
    out["finished"] = out["end_utc"] <= as_of
    return out[cols].reset_index(drop=True)


def daily_label(times_utc: pd.Series) -> pd.Series:
    """The research trading day (ending 17:00 New York) each bar belongs to, as build_daily_bars labels it."""
    local = times_utc.dt.tz_convert(NEW_YORK).dt.tz_localize(None)
    return (local + pd.Timedelta(hours=7)).dt.date


# --- direction, volatility, structure -------------------------------------------------------------------------------------


def swings(bars: pd.DataFrame, n: int = SWING_BARS) -> pd.DataFrame:
    """Confirmed swing highs and lows of FINISHED bars: kind, time_utc, price, confirmed_at."""
    done = bars[bars["finished"]].reset_index(drop=True)
    cols = ["kind", "time_utc", "price", "confirmed_at"]
    if len(done) < 2 * n + 1:
        return pd.DataFrame(columns=cols)
    high, low = done["high"].astype(float), done["low"].astype(float)
    # The n bars before (min_periods=n: none at the start) and the n bars after (none at the end: not confirmed yet).
    before_h = high.shift(1).rolling(n, min_periods=n).max()
    after_h = high[::-1].shift(1).rolling(n, min_periods=n).max()[::-1]
    before_l = low.shift(1).rolling(n, min_periods=n).min()
    after_l = low[::-1].shift(1).rolling(n, min_periods=n).min()[::-1]
    confirmed = done["end_utc"].shift(-n)
    is_high = (high > before_h) & (high > after_h)
    is_low = (low < before_l) & (low < after_l)
    parts = [pd.DataFrame({"kind": kind, "time_utc": done["time_utc"][mask], "price": series[mask],
                           "confirmed_at": confirmed[mask]})
             for kind, mask, series in (("high", is_high, high), ("low", is_low, low))]
    out = pd.concat(parts).sort_values(["confirmed_at", "time_utc"], kind="stable")
    return out[cols].reset_index(drop=True)


def structure(points: pd.DataFrame) -> tuple[str, str]:
    """(label, sentence) from the last two confirmed swing highs and the last two confirmed swing lows."""
    highs = points[points["kind"] == "high"]["price"].to_numpy()
    lows = points[points["kind"] == "low"]["price"].to_numpy()
    if len(highs) < 2 or len(lows) < 2:
        return "unclear", "Not enough confirmed swing points yet."
    hh, hl = highs[-1] > highs[-2], lows[-1] > lows[-2]
    lh, ll = highs[-1] < highs[-2], lows[-1] < lows[-2]
    pair = f"highs {highs[-2]:.2f} → {highs[-1]:.2f}, lows {lows[-2]:.2f} → {lows[-1]:.2f}"
    if hh and hl:
        return "up", f"Higher highs and higher lows ({pair})."
    if lh and ll:
        return "down", f"Lower highs and lower lows ({pair})."
    return "mixed", f"Mixed swings, no clear structure ({pair})."


@dataclass
class TimeframeView:
    timeframe: str
    last_close: Optional[float]
    last_end: Optional[pd.Timestamp]          # end of the newest finished bar
    finished_bars: int
    incomplete_bars: int                      # finished bars built from fewer M15 bars than a full bar has
    average: Optional[float]
    atr: Optional[float]
    strength: Optional[float]                 # (close - average) / ATR
    vol_percentile: Optional[float]
    structure: str
    structure_text: str
    swings: pd.DataFrame = field(repr=False)
    forming_start: Optional[pd.Timestamp] = None
    forming_bars: int = 0

    @property
    def direction(self) -> str:
        if self.strength is None:
            return "unknown"
        size = "strong" if abs(self.strength) >= conditions.STRONG_TREND else "mild"
        return f"{size} up" if self.strength > 0 else f"{size} down" if self.strength < 0 else "flat"

    @property
    def volatility(self) -> str:
        return conditions._vol_label(np.nan if self.vol_percentile is None else self.vol_percentile)


def _num(x) -> Optional[float]:
    return None if x is None or pd.isna(x) else float(x)


def timeframe_view(bars: pd.DataFrame, timeframe: str) -> TimeframeView:
    done = bars[bars["finished"]].reset_index(drop=True)
    forming = bars[~bars["finished"]]
    points = swings(bars)
    label, text = structure(points)
    if done.empty:
        return TimeframeView(timeframe, None, None, 0, 0, None, None, None, None, label, text, points)
    average = done["close"].rolling(AVERAGE_BARS, min_periods=AVERAGE_BARS).mean().iloc[-1]
    atr_series = atr_sma(done, ATR_BARS)
    atr = atr_series.iloc[-1]
    strength = (done["close"].iloc[-1] - average) / atr if pd.notna(average) and pd.notna(atr) and atr > 0 else None
    prior = atr_series.iloc[-VOL_LOOKBACK - 1:-1].dropna()
    pct = float((prior < atr).mean()) if len(prior) >= VOL_LOOKBACK and pd.notna(atr) else None
    incomplete = int((~done["complete"].astype(bool)).sum())
    return TimeframeView(
        timeframe, float(done["close"].iloc[-1]), pd.Timestamp(done["end_utc"].iloc[-1]), int(len(done)), incomplete,
        _num(average), _num(atr), _num(strength), pct, label, text, points,
        pd.Timestamp(forming["time_utc"].iloc[0]) if not forming.empty else None,
        int(forming["source_bars"].iloc[0]) if not forming.empty else 0)


# --- support and resistance -----------------------------------------------------------------------------------------------


@dataclass
class Level:
    price: float
    name: str
    side: str                     # "above" or "below" the last price
    distance: float               # absolute, USD
    distance_atr: Optional[float]  # in H1 ATRs


def levels(daily: pd.DataFrame, views: dict[str, TimeframeView], price: float, atr: Optional[float],
           per_side: int = 3, swings_per_tf: int = 6) -> list[Level]:
    """The nearest `per_side` levels above and below `price`, from the previous finished day and week and confirmed
    H1 and H4 swing points. Every level existed before the moment described."""
    found: list[tuple[float, str]] = []
    days = daily[daily["finished"]]
    if not days.empty:
        last = days.iloc[-1]
        found += [(float(last["high"]), "Previous day high"), (float(last["low"]), "Previous day low")]
        week = pd.to_datetime(daily_label(days["time_utc"])).dt.to_period("W-SUN")
        current = pd.Timestamp(daily_label(daily["time_utc"]).iloc[-1]).to_period("W-SUN")
        before = days[(week < current).to_numpy()]
        if not before.empty:
            wk = week[(week < current).to_numpy()]
            prev = before[(wk == wk.max()).to_numpy()]
            found += [(float(prev["high"].max()), "Previous week high"), (float(prev["low"].min()), "Previous week low")]
    for tf in ("H4", "H1"):
        view = views.get(tf)
        if view is None or view.swings.empty:
            continue
        for _, s in view.swings.tail(swings_per_tf).iterrows():
            found.append((float(s["price"]), f"{tf} swing {s['kind']} ({s['time_utc']:%d %b %H:%M} UTC)"))
    out = []
    for value, name in found:
        if value == price:
            continue
        side = "above" if value > price else "below"
        dist = abs(value - price)
        out.append(Level(value, name, side, dist, dist / atr if atr else None))
    above = sorted([l for l in out if l.side == "above"], key=lambda l: l.distance)[:per_side]
    below = sorted([l for l in out if l.side == "below"], key=lambda l: l.distance)[:per_side]
    return sorted(above, key=lambda l: -l.price) + sorted(below, key=lambda l: -l.price)


# --- session and condition ------------------------------------------------------------------------------------------------


def session_now(moment: pd.Timestamp) -> str:
    """The research engine's session windows (London clock, by the open time of the bar now forming)."""
    local = pd.Timestamp(moment).tz_convert(LONDON)
    minute = local.hour * 60 + local.minute
    for name, (start, end) in SESSIONS.items():
        if minutes_of_day(parse_hhmm(start)) <= minute < minutes_of_day(parse_hhmm(end)):
            return SESSION_LABELS[name]
    return "Between the main sessions"


@dataclass
class Condition:
    label: str                    # Trending up, Trending down, Volatile, Ranging, Mixed
    reasons: list[str]


def classify(views: dict[str, TimeframeView]) -> Condition:
    """Fixed rules, in this order. A description of the moment, not a forecast."""
    h1, h4, d1 = views.get("H1"), views.get("H4"), views.get("D1")
    if h1 is not None and h1.vol_percentile is not None and h1.vol_percentile >= VOLATILE_PERCENTILE:
        return Condition("Volatile", [f"The hourly ATR ({h1.atr:.2f} USD) is above {h1.vol_percentile:.0%} of the "
                                      f"previous {VOL_LOOKBACK} hours."])
    if h4 is None or d1 is None or h4.strength is None or d1.strength is None:
        return Condition("Not enough data", ["The H4 and daily direction both need 20 finished bars and ATR(14)."])
    same = np.sign(h4.strength) == np.sign(d1.strength) != 0
    strong = max(abs(h4.strength), abs(d1.strength)) >= conditions.STRONG_TREND
    way = "up" if h4.strength > 0 else "down"
    if same and strong and h4.structure == way:
        return Condition(f"Trending {way}", [
            f"Daily: {d1.direction} ({d1.strength:+.2f} ATR from its 20-day average).",
            f"H4: {h4.direction} ({h4.strength:+.2f} ATR from its 20-bar average).",
            f"H4 structure: {h4.structure_text}"])
    if abs(h4.strength) < RANGE_STRENGTH and h4.structure in ("mixed", "unclear"):
        return Condition("Ranging", [
            f"H4 price is only {h4.strength:+.2f} ATR from its 20-bar average.",
            f"H4 structure: {h4.structure_text}"])
    return Condition("Mixed", [
        f"Daily: {d1.direction} ({d1.strength:+.2f} ATR); H4: {h4.direction} ({h4.strength:+.2f} ATR).",
        f"H4 structure: {h4.structure_text}",
        "The timeframes do not agree enough to call it a trend or a range."])


# --- everything together ---------------------------------------------------------------------------------------------------


@dataclass
class Intelligence:
    as_of: pd.Timestamp
    price: float
    views: dict[str, TimeframeView]
    levels: list[Level]
    condition: Condition
    session: str

    def summary(self) -> list[str]:
        """Plain-English sentences; every number comes from the calculations above."""
        lines = [f"{self.condition.label}. " + " ".join(self.condition.reasons)]
        above = [l for l in self.levels if l.side == "above"]
        below = [l for l in self.levels if l.side == "below"]
        if above:
            near = min(above, key=lambda l: l.distance)
            lines.append(f"Nearest level above: {near.price:.2f} ({near.name}), {near.distance:.2f} USD away.")
        if below:
            near = min(below, key=lambda l: l.distance)
            lines.append(f"Nearest level below: {near.price:.2f} ({near.name}), {near.distance:.2f} USD away.")
        lines.append(f"Session: {self.session}.")
        return lines


def analyse(m15: pd.DataFrame, clock: ServerClock, as_of: pd.Timestamp) -> Intelligence:
    """Everything above, as known at `as_of`: only M15 bars finished by then are used."""
    done = finished(m15, as_of)
    if done.empty:
        raise ValueError("no finished bar before that moment")
    bars = {tf: timeframe_bars(m15, tf, clock, as_of) for tf in TIMEFRAMES}
    views = {tf: timeframe_view(bars[tf], tf) for tf in TIMEFRAMES}
    price = float(done["close"].iloc[-1])
    return Intelligence(as_of, price, views, levels(bars["D1"], views, price, views["H1"].atr),
                        classify(views), session_now(as_of))


def current_status(store, hours: MarketHours, now: Optional[pd.Timestamp] = None) -> MarketStatus:
    """market_status() for the live database `store` (a marketlab.live.feed.LiveStore, or None before any data)."""
    from marketlab.live.feed import feed_status

    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    if store is None:
        return market_status("NO FEED", None, None, hours, now)
    feed = feed_status(store, now=now)
    return market_status(feed.state, feed.age_seconds, store.price_changed_at(), hours, now)


def in_the_way(found: list[Level], entry: float, target: float) -> list[Level]:
    """Levels strictly between an entry and its target: prices where the move has met turning points before.
    An explanation only; approved strategies' rules don't use it."""
    low, high = sorted((entry, target))
    return sorted([l for l in found if low < l.price < high], key=lambda l: abs(l.price - entry))


# --- economic calendar (from MT5, script 1.10+) ------------------------------------------------------------------------

NEWS_MINUTES = 30             # a high-importance event this close to an entry is mentioned on the opportunity


def upcoming_events(calendar: pd.DataFrame, now: pd.Timestamp, ahead_hours: int = 48,
                    back_hours: int = 12) -> pd.DataFrame:
    """Moderate and high importance events from `back_hours` ago to `ahead_hours` ahead, by time. Events whose
    time could not be converted (a daylight-saving change) are left out; the page says how many."""
    if calendar.empty:
        return calendar
    t = calendar["time_utc"]
    keep = (calendar["importance"].isin(["moderate", "high"]) & t.notna()
            & (t >= now - pd.Timedelta(hours=back_hours)) & (t <= now + pd.Timedelta(hours=ahead_hours)))
    return calendar[keep].sort_values("time_utc").reset_index(drop=True)


def news_near(calendar: pd.DataFrame, moment: pd.Timestamp, minutes: int = NEWS_MINUTES) -> pd.DataFrame:
    """High-importance events within `minutes` before or after `moment` (only those with an exact time)."""
    if calendar.empty:
        return calendar
    t = calendar["time_utc"]
    window = pd.Timedelta(minutes=minutes)
    keep = ((calendar["importance"] == "high") & (calendar["time_mode"] == "exact") & t.notna()
            & (t >= moment - window) & (t <= moment + window))
    return calendar[keep].sort_values("time_utc").reset_index(drop=True)
