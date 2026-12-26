"""Live market intelligence: multi-timeframe bars, swings, structure, levels, condition and market status."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlab.live import intelligence as it
from marketlab.timeutils import parse_server_timezone

ATHENS = parse_server_timezone("Europe/Athens")
UTC = "UTC"


def _m15(times, opens, highs, lows, closes) -> pd.DataFrame:
    return pd.DataFrame({"time_utc": pd.to_datetime(times, utc=True), "open": opens, "high": highs, "low": lows,
                         "close": closes})


def _walk(start="2026-10-05 00:00", days=70, seed=3) -> pd.DataFrame:
    """Weekday M15 bars (a random walk), weekends left empty as the market leaves them."""
    t = pd.date_range(start, periods=days * 96, freq="15min", tz=UTC)
    t = t[t.tz_convert("America/New_York").day_of_week < 5]
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0, 1.5, len(t)))
    open_ = np.r_[close[0], close[:-1]]
    spread = rng.uniform(0.2, 2.0, len(t))
    return _m15(t, open_, np.maximum(open_, close) + spread, np.minimum(open_, close) - spread, close)


def _frame(highs, lows, start="2026-12-01 10:00", step="1h") -> pd.DataFrame:
    t = pd.date_range(start, periods=len(highs), freq=step, tz=UTC)
    return pd.DataFrame({"time_utc": t, "end_utc": t + pd.Timedelta(step), "open": lows, "high": highs, "low": lows,
                         "close": highs, "source_bars": 4, "expected_bars": 4.0, "complete": True, "finished": True})


# --- timeframe bars -----------------------------------------------------------------------------------------------------


def test_h1_bar_by_hand_and_only_finished_m15_bars_are_used() -> None:
    m15 = _m15(["2026-12-01 10:00", "2026-12-01 10:15", "2026-12-01 10:30", "2026-12-01 10:45", "2026-12-01 11:00"],
               [10, 11, 12, 13, 14], [12, 15, 13, 14, 99], [9, 10, 8, 12, 1], [11, 12, 13, 14, 50])
    # At 11:10 the 11:00 bar is still forming: it must not appear anywhere.
    h1 = it.timeframe_bars(m15, "H1", ATHENS, pd.Timestamp("2026-12-01 11:10", tz=UTC))
    assert len(h1) == 1
    row = h1.iloc[0]
    assert (row["open"], row["high"], row["low"], row["close"]) == (10, 15, 8, 14)
    assert row["source_bars"] == 4 and row["complete"] and row["finished"]
    assert row["end_utc"] == pd.Timestamp("2026-12-01 11:00", tz=UTC)


def test_a_missing_m15_bar_makes_a_short_bar_and_a_forming_bar_is_marked_unfinished() -> None:
    m15 = _m15(["2026-12-01 10:00", "2026-12-01 10:30", "2026-12-01 10:45", "2026-12-01 11:00"],
               [1, 1, 1, 1], [2, 2, 2, 2], [0, 0, 0, 0], [1, 1, 1, 1])
    h1 = it.timeframe_bars(m15, "H1", ATHENS, pd.Timestamp("2026-12-01 11:20", tz=UTC))
    assert list(h1["source_bars"]) == [3, 1]
    assert list(h1["complete"]) == [False, False]
    assert list(h1["finished"]) == [True, False]          # the 11:00 hour is still forming at 11:20


def test_h4_bars_follow_the_broker_server_clock() -> None:
    # Athens is UTC+2 in December: the server's 00:00 H4 bar starts at 22:00 UTC.
    m15 = _m15(["2026-12-01 21:45", "2026-12-01 22:00", "2026-12-01 22:15"], [1, 2, 3], [1, 2, 3], [1, 2, 3], [1, 2, 3])
    h4 = it.timeframe_bars(m15, "H4", ATHENS, pd.Timestamp("2026-12-02 06:00", tz=UTC))
    assert list(h4["time_utc"]) == [pd.Timestamp("2026-12-01 18:00", tz=UTC), pd.Timestamp("2026-12-01 22:00", tz=UTC)]
    assert list(h4["source_bars"]) == [1, 2]


def test_d1_bars_use_the_research_trading_day() -> None:
    # 17:00 New York = 22:00 UTC in December: a bar at 22:00 UTC starts the next trading day.
    m15 = _m15(["2026-12-01 21:45", "2026-12-01 22:00"], [1, 5], [2, 6], [0, 4], [1, 5])
    d1 = it.timeframe_bars(m15, "D1", ATHENS, pd.Timestamp("2026-12-01 23:00", tz=UTC))
    assert list(d1["source_bars"]) == [1, 1]
    assert list(d1["finished"]) == [True, False]
    assert d1["end_utc"].iloc[0] == pd.Timestamp("2026-12-01 22:00", tz=UTC)
    assert d1["time_utc"].iloc[1] == pd.Timestamp("2026-12-01 22:00", tz=UTC)


def test_unknown_timeframe_is_refused() -> None:
    with pytest.raises(ValueError):
        it.timeframe_bars(_walk(days=2), "M7", ATHENS, pd.Timestamp("2026-10-07", tz=UTC))


# --- swings and structure ---------------------------------------------------------------------------------------------------


def test_swing_by_hand_with_its_confirmation_delay() -> None:
    bars = _frame([10, 11, 15, 12, 11, 13], [5, 6, 9, 7, 4, 8])
    pts = it.swings(bars)
    high = pts[pts["kind"] == "high"].iloc[0]
    assert high["price"] == 15 and high["time_utc"] == bars["time_utc"].iloc[2]
    # Known only when the 2nd bar after it has finished.
    assert high["confirmed_at"] == bars["end_utc"].iloc[4]
    # The low of 4 at bar 4 has only one bar after it: not confirmed, not reported.
    assert (pts["kind"] == "low").sum() == 0


def test_a_high_with_only_one_finished_bar_after_it_is_not_yet_a_swing() -> None:
    assert it.swings(_frame([10, 11, 12, 13, 16, 14], [5] * 6)).query("kind == 'high'").empty


def test_a_swing_needs_to_beat_both_sides_strictly() -> None:
    assert it.swings(_frame([10, 11, 15, 15, 11, 10], [5] * 6)).query("kind == 'high'").empty


def test_unfinished_bars_never_confirm_a_swing() -> None:
    bars = _frame([10, 11, 15, 12, 11], [5, 6, 9, 7, 6])
    bars.loc[4, "finished"] = False
    assert it.swings(bars).empty


@pytest.mark.parametrize("highs,lows,label", [
    ([1, 3], [0, 2], "up"), ([3, 1], [2, 0], "down"), ([1, 3], [2, 0], "mixed"), ([1], [0, 2], "unclear")])
def test_structure_words(highs, lows, label) -> None:
    pts = pd.DataFrame({"kind": ["high"] * len(highs) + ["low"] * len(lows), "price": highs + lows})
    assert it.structure(pts)[0] == label


# --- direction and volatility by hand ----------------------------------------------------------------------------------------


def test_direction_strength_by_hand() -> None:
    closes = [100.0] * 24 + [110.0]
    bars = _frame([c + 1 for c in closes], [c - 1 for c in closes])
    bars["close"] = closes
    view = it.timeframe_view(bars, "H1")
    # ATR(14): thirteen ranges of 2 and the last true range max(2, 111-100, 109-100) = 11.
    assert view.atr == pytest.approx(37 / 14)
    assert view.average == pytest.approx(100.5)
    assert view.strength == pytest.approx(9.5 / (37 / 14))
    assert view.direction == "strong up"
    assert view.vol_percentile is None                    # fewer than 250 earlier ATRs: not judged


# --- no look-ahead -----------------------------------------------------------------------------------------------------------


def _key(intel: it.Intelligence):
    views = {tf: (v.last_close, v.strength, v.vol_percentile, v.structure, len(v.swings)) for tf, v in intel.views.items()}
    return views, [(l.price, l.name) for l in intel.levels], intel.condition.label


def test_the_analysis_at_a_moment_ignores_every_later_bar() -> None:
    bars = _walk()
    moment = pd.Timestamp("2026-11-20 14:37", tz=UTC)
    before = it.analyse(bars[bars["time_utc"] < moment - pd.Timedelta(minutes=7)], ATHENS, moment)
    changed = bars.copy()
    later = changed["time_utc"] + it.BAR > moment         # the bar forming at 14:37 and everything after it
    changed.loc[later, ["open", "high", "low", "close"]] = 99999.0
    assert _key(it.analyse(changed, ATHENS, moment)) == _key(before)
    assert _key(it.analyse(bars, ATHENS, moment)) == _key(before)


def test_every_swing_and_level_existed_at_that_moment() -> None:
    bars = _walk()
    moment = pd.Timestamp("2026-11-27 09:00", tz=UTC)
    intel = it.analyse(bars, ATHENS, moment)
    for view in intel.views.values():
        assert view.swings.empty or (view.swings["confirmed_at"] <= moment).all()
        assert view.last_end is None or view.last_end <= moment
    assert intel.levels and all(l.price != intel.price for l in intel.levels)


def test_analysis_needs_a_finished_bar() -> None:
    bars = _walk(days=1)
    with pytest.raises(ValueError):
        it.analyse(bars, ATHENS, bars["time_utc"].min())


# --- levels -----------------------------------------------------------------------------------------------------------------


def _days(rows) -> pd.DataFrame:
    """rows: (trading day, high, low, finished). time_utc = the day's first bar (18:00 New York the evening before)."""
    out = []
    for day, high, low, done in rows:
        start = pd.Timestamp(f"{day} 18:00", tz="America/New_York") - pd.Timedelta(days=1)
        out.append({"time_utc": start.tz_convert(UTC), "end_utc": start.tz_convert(UTC) + pd.Timedelta(hours=23),
                    "open": low, "high": high, "low": low, "close": high, "finished": done})
    return pd.DataFrame(out)


def test_previous_day_and_week_levels_by_hand() -> None:
    daily = _days([("2026-12-07", 120, 90, True), ("2026-12-09", 130, 95, True),       # Mon, Wed of last week
                   ("2026-12-14", 112, 101, True), ("2026-12-15", 108, 103, False)])   # Mon done, Tue forming
    empty = it.TimeframeView("H1", None, None, 0, 0, None, None, None, None, "unclear", "", pd.DataFrame())
    found = it.levels(daily, {"H1": empty, "H4": empty}, price=105.0, atr=2.0)
    by_name = {l.name: l for l in found}
    assert by_name["Previous day high"].price == 112 and by_name["Previous day low"].price == 101
    assert by_name["Previous week high"].price == 130 and by_name["Previous week low"].price == 90
    assert by_name["Previous day high"].distance_atr == pytest.approx(3.5)
    assert [l.side for l in found] == ["above", "above", "below", "below"]


def test_a_level_exactly_at_the_price_is_neither_above_nor_below() -> None:
    daily = _days([("2026-12-14", 105, 101, True)])
    found = it.levels(daily, {}, price=105.0, atr=None)
    assert [l.price for l in found] == [101]


def test_only_the_nearest_levels_per_side_are_kept() -> None:
    daily = _days([("2026-12-14", 200, 1, True)])
    pts = pd.DataFrame({"kind": ["high"] * 5 + ["low"], "price": [110, 120, 130, 140, 150, 100],
                        "time_utc": pd.Timestamp("2026-12-14", tz=UTC), "confirmed_at": pd.Timestamp("2026-12-14", tz=UTC)})
    view = it.TimeframeView("H4", None, None, 0, 0, None, None, None, None, "unclear", "", pts)
    found = it.levels(daily, {"H4": view}, price=105.0, atr=None, per_side=2)
    assert [l.price for l in found] == [120, 110, 100, 1]


# --- session and condition --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utc,session", [
    ("2026-12-01 07:30", "London session"), ("2026-12-01 12:00", "Between the main sessions"),
    ("2026-07-01 06:30", "London session"),            # 07:30 in London summer time
    ("2026-12-01 13:00", "New York session"), ("2026-12-01 05:59", "Asian session"),
    ("2026-12-01 11:00", "Between the main sessions")])                       # a session's end is not in it
def test_session_on_the_london_clock(utc, session) -> None:
    assert it.session_now(pd.Timestamp(utc, tz=UTC)) == session


def _view(tf, strength=None, structure="unclear", vol=None) -> it.TimeframeView:
    return it.TimeframeView(tf, 100.0, None, 30, 0, 100.0, 2.0, strength, vol, structure, structure, pd.DataFrame())


@pytest.mark.parametrize("h1,h4,d1,label", [
    (_view("H1", vol=0.95), _view("H4", 1.5, "up"), _view("D1", 1.2), "Volatile"),
    (_view("H1", vol=0.5), _view("H4", 1.5, "up"), _view("D1", 0.3), "Trending up"),
    (_view("H1", vol=0.5), _view("H4", -0.4, "down"), _view("D1", -1.1), "Trending down"),  # one strong is enough
    (_view("H1", vol=0.5), _view("H4", -1.2, "down"), _view("D1", -0.2), "Trending down"),
    (_view("H1", vol=0.5), _view("H4", 1.5, "mixed"), _view("D1", 1.2), "Mixed"),         # structure disagrees
    (_view("H1", vol=0.5), _view("H4", 0.6, "up"), _view("D1", 0.5), "Mixed"),            # neither is strong
    (_view("H1", vol=0.5), _view("H4", 1.5, "up"), _view("D1", -1.2), "Mixed"),           # directions disagree
    (_view("H1", vol=0.5), _view("H4", 0.3, "mixed"), _view("D1", 1.5), "Ranging"),
    (_view("H1", vol=0.5), _view("H4", 0.3, "up"), _view("D1", 1.5), "Trending up"),
    (_view("H1"), _view("H4"), _view("D1", 1.0), "Not enough data"),
])
def test_condition_rules(h1, h4, d1, label) -> None:
    assert it.classify({"H1": h1, "H4": h4, "D1": d1}).label == label


def test_volatile_threshold_is_inclusive_and_strong_trend_starts_at_one_atr() -> None:
    assert it.classify({"H1": _view("H1", vol=0.9), "H4": _view("H4"), "D1": _view("D1")}).label == "Volatile"
    assert it.classify({"H1": _view("H1", vol=0.89), "H4": _view("H4", 1.0, "up"),
                        "D1": _view("D1", 0.1)}).label == "Trending up"
    assert it.classify({"H1": _view("H1", vol=0.89), "H4": _view("H4", 0.99, "up"),
                        "D1": _view("D1", 0.1)}).label == "Mixed"


# --- usual hours and market status -----------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def hours() -> it.MarketHours:
    return it.market_hours(_walk(start="2026-09-07 00:00", days=60))


def test_usual_hours_are_learned_from_the_data(hours) -> None:
    assert hours.weeks >= 7
    assert hours.usually_open(pd.Timestamp("2026-12-02 15:00", tz=UTC)) is True      # a Wednesday
    assert hours.usually_open(pd.Timestamp("2026-12-05 15:00", tz=UTC)) is False     # a Saturday
    # The fixture has bars from Monday 00:00 New York, so that is when it "reopens".
    assert hours.next_open(pd.Timestamp("2026-12-05 15:00", tz=UTC)) == pd.Timestamp("2026-12-07 05:00", tz=UTC)


def test_an_hour_open_in_only_a_minority_of_weeks_is_not_usually_open() -> None:
    bars = _walk(start="2026-09-07 00:00", days=29)      # four whole weeks and one Monday
    saturday = bars.iloc[:1].assign(time_utc=pd.Timestamp("2026-09-12 15:00", tz=UTC))   # once, one Saturday
    hours = it.market_hours(pd.concat([bars, saturday]).sort_values("time_utc"))
    assert hours.weeks == 4 and hours.share[5 * 24 + 11] == pytest.approx(0.25)   # Saturday 11:00 New York
    assert hours.usually_open(pd.Timestamp("2026-12-05 16:00", tz=UTC)) is False


def test_the_unfinished_newest_week_is_not_counted() -> None:
    bars = _walk(start="2026-09-07 00:00", days=15)        # two whole weeks and one Monday
    assert it.market_hours(bars).weeks == 2


def test_no_history_means_no_claim_about_hours() -> None:
    empty = it.market_hours(_walk(days=1).iloc[0:0])
    assert empty.weeks == 0 and empty.usually_open(pd.Timestamp("2026-12-02", tz=UTC)) is None


WED = pd.Timestamp("2026-12-02 15:00", tz=UTC)
SAT = pd.Timestamp("2026-12-05 15:00", tz=UTC)


@pytest.mark.parametrize("feed,age,quote_age,now,state", [
    ("NO FEED", None, None, WED, "NO FEED"),
    ("LIVE", 5, 30, WED, "LIVE"),
    ("LIVE", 5, it.QUIET_SECONDS, WED, "LIVE"),
    ("LIVE", 5, it.QUIET_SECONDS + 1, WED, "NO PRICES"),
    ("LIVE", 5, None, WED, "NO PRICES"),
    ("LIVE", 5, 30_000, SAT, "MARKET CLOSED"),
    ("STALE", 90_000, 90_000, SAT, "MARKET CLOSED"),
    ("STALE", 600, 600, WED, "STALE"),
])
def test_market_status(hours, feed, age, quote_age, now, state) -> None:
    quote = now - pd.Timedelta(seconds=quote_age) if quote_age is not None else None
    status = it.market_status(feed, age, quote, hours, now)
    assert status.state == state
    assert status.live == (state == "LIVE")
    if state == "MARKET CLOSED":
        assert status.reopens == pd.Timestamp("2026-12-07 05:00", tz=UTC) and "reopens" in status.detail


def test_levels_in_the_way_are_strictly_between_entry_and_target() -> None:
    found = [it.Level(p, f"L{p}", "above", 0, None) for p in (100.0, 102.0, 104.0, 106.0, 98.0)]
    assert [l.price for l in it.in_the_way(found, 100.0, 106.0)] == [102.0, 104.0]
    assert [l.price for l in it.in_the_way(found, 106.0, 100.0)] == [104.0, 102.0]     # a sell: nearest first


def test_current_status_reads_the_live_store(tmp_path, hours) -> None:
    from marketlab.live.feed import LiveStore

    now = pd.Timestamp("2026-12-02 15:00", tz=UTC)
    assert it.current_status(None, hours, now).state == "NO FEED"
    store = LiveStore(tmp_path / "live.sqlite")

    def send(at, bid):
        # server_time is the broker's clock at sending, as the MT5 script sends it: always "now".
        store.accept_message({"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "bars": [],
                              "quote": {"bid": bid, "ask": bid + 0.2, "server_time": int(at.timestamp())}},
                             parse_server_timezone("Etc/UTC"), now=at.to_pydatetime())

    send(now, 2000.0)
    assert it.current_status(store, hours, now + pd.Timedelta(seconds=5)).state == "NO PRICES"   # no change seen yet
    send(now + pd.Timedelta(seconds=5), 2000.5)
    assert store.price_changed_at() == now + pd.Timedelta(seconds=5)
    assert it.current_status(store, hours, now + pd.Timedelta(seconds=10)).state == "LIVE"
    # The same quote keeps arriving with a fresh server_time: messages are fresh, but prices are not moving.
    for k in range(1, 8):
        send(now + pd.Timedelta(seconds=5 + 60 * k), 2000.5)
    later = now + pd.Timedelta(seconds=5 + 60 * 7 + 3)
    assert store.price_changed_at() == now + pd.Timedelta(seconds=5)
    assert it.current_status(store, hours, later).state == "NO PRICES"
    assert it.current_status(store, hours, now + pd.Timedelta(hours=2)).state == "STALE"


def test_price_change_time_on_an_empty_store(tmp_path) -> None:
    from marketlab.live.feed import LiveStore

    assert LiveStore(tmp_path / "live.sqlite").price_changed_at() is None


def _calendar(rows) -> pd.DataFrame:
    """rows: (time UTC or None, importance, mode, name)."""
    return pd.DataFrame([{"value_id": i + 1, "time_utc": pd.Timestamp(t, tz=UTC) if t else pd.NaT, "importance": imp,
                          "time_mode": mode, "name": name, "currency": "USD"} for i, (t, imp, mode, name) in
                         enumerate(rows)]).astype({"time_utc": "datetime64[ns, UTC]"})


def test_upcoming_events_window_and_importance() -> None:
    cal = _calendar([("2026-12-02 01:00", "high", "exact", "too old"), ("2026-12-02 04:00", "high", "exact", "recent"),
                     ("2026-12-03 15:00", "moderate", "exact", "ahead"), ("2026-12-03 16:00", "low", "exact", "low"),
                     ("2026-12-04 16:01", "high", "exact", "too far"), (None, "high", "exact", "no time")])
    now = pd.Timestamp("2026-12-02 16:00", tz=UTC)
    assert list(it.upcoming_events(cal, now)["name"]) == ["recent", "ahead"]


def test_news_near_an_entry_is_high_importance_with_an_exact_time_only() -> None:
    cal = _calendar([("2026-12-02 13:30", "high", "exact", "payrolls"), ("2026-12-02 13:30", "moderate", "exact", "m"),
                     ("2026-12-02 13:30", "high", "all day", "holiday"), ("2026-12-02 14:31", "high", "exact", "late")])
    assert list(it.news_near(cal, pd.Timestamp("2026-12-02 14:00", tz=UTC))["name"]) == ["payrolls"]
    assert list(it.news_near(cal, pd.Timestamp("2026-12-02 13:00", tz=UTC))["name"]) == ["payrolls"]   # 30 min, inclusive
    assert it.news_near(cal, pd.Timestamp("2026-12-02 12:59", tz=UTC)).empty
