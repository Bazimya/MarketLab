"""Research-candidate rule templates: spec checks, every family on hand-built bars, and no look-ahead.

Prices are invented test numbers, not market data. Dates are in January, when London = UTC.

Hand-built "flat" series: M15 bars on weekdays 00:00-23:45 UTC, every bar open = close = 1000, high 1000.5,
low 999.5. So every true range is 1 and ATR(14) = 1 (hand check: max(1, |1000.5 - 1000|, |999.5 - 1000|) = 1).
A test then changes a few bars. When a bar closes at 1002 with high 1002.5 and low 1001.5 after a 1000 close,
its true range is max(1, 2.5, 1.5) = 2.5, so ATR(14) on that bar = (13 x 1 + 2.5) / 14 = 15.5 / 14.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlab.strategies import templates as T

ATR_AFTER_JUMP = 15.5 / 14


def flat(start: str = "2025-01-06", weekdays: int = 10, level: float = 1000.0) -> pd.DataFrame:
    days = pd.bdate_range(start, periods=weekdays)
    t = pd.Series([ts for d in days for ts in pd.date_range(f"{d.date()} 00:00", f"{d.date()} 23:45",
                                                            freq="15min", tz="UTC")])
    return pd.DataFrame({"time_utc": t, "open": level, "high": level + 0.5, "low": level - 0.5, "close": level})


def set_bar(bars: pd.DataFrame, when: str, o: float, h: float, l: float, c: float) -> None:
    i = bars.index[bars["time_utc"] == pd.Timestamp(when, tz="UTC")][0]
    bars.loc[i, ["open", "high", "low", "close"]] = [o, h, l, c]


def spec(family: str, **over) -> dict:
    params = {"breakout": {"lookback_bars": 16}, "range_breakout": {}, "pullback": {"average_bars": 20},
              "reversal": {}, "momentum": {"lookback_bars": 4, "threshold_atr": 1.5}}[family]
    s = {"template_version": "1", "family": family, "params": params, "session": "london",
         "trend_filter": "with" if family == "pullback" else "none", "volatility_filter": "any",
         "stop_atr": 2.0, "target_r": 1.0}
    s.update(over)
    return s


def random_walk(weekdays: int = 130, seed: int = 7) -> pd.DataFrame:
    days = pd.bdate_range("2025-01-06", periods=weekdays)
    t = pd.Series([ts for d in days for ts in pd.date_range(f"{d.date()} 00:00", f"{d.date()} 23:45",
                                                            freq="15min", tz="UTC")])
    rng = np.random.default_rng(seed)
    scale = np.repeat(rng.uniform(0.3, 2.0, weekdays), 96)        # some calm days, some wild ones
    close = 2000 + np.cumsum(rng.normal(0, 1, len(t)) * scale)
    open_ = np.concatenate([[2000.0], close[:-1]])
    wick = np.abs(rng.normal(0, 0.5, len(t))) * scale
    return pd.DataFrame({"time_utc": t, "open": open_, "high": np.maximum(open_, close) + wick,
                         "low": np.minimum(open_, close) - wick, "close": close})


# --- specs ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change, message", [
    ({"family": "grid"}, "unknown family"),
    ({"session": "sydney"}, "unknown session"),
    ({"trend_filter": "sideways"}, "unknown trend filter"),
    ({"volatility_filter": "calm"}, "unknown volatility filter"),
    ({"stop_atr": 0}, "positive"),
    ({"target_r": -1}, "positive"),
    ({"params": {"lookback_bars": 16, "extra": 1}}, "needs parameters"),
    ({"params": {}}, "needs parameters"),
    ({"template_version": "2"}, "not supported"),
])
def test_bad_specs_are_refused(change, message):
    with pytest.raises(T.TemplateError, match=message):
        T.check_spec({**spec("breakout"), **change})


def test_family_rules_are_enforced_in_the_spec():
    with pytest.raises(T.TemplateError, match="trend_filter must be 'with'"):
        T.check_spec(spec("pullback", trend_filter="none"))
    with pytest.raises(T.TemplateError, match="Asian range itself"):
        T.check_spec(spec("range_breakout", session="asia"))
    with pytest.raises(T.TemplateError, match="spec keys wrong"):
        T.check_spec({k: v for k, v in spec("reversal").items() if k != "session"})


def test_spec_hash_is_stable_and_changes_with_any_rule():
    a = spec("breakout")
    reordered = dict(reversed(list(a.items())))
    assert T.spec_hash(a) == T.spec_hash(reordered) == T.spec_hash({**a, "stop_atr": 2})   # 2 and 2.0 are one rule
    hashes = {T.spec_hash(a), T.spec_hash({**a, "stop_atr": 1.5}), T.spec_hash({**a, "session": "new_york"}),
              T.spec_hash({**a, "params": {"lookback_bars": 96}}), T.spec_hash({**a, "volatility_filter": "exclude_low"})}
    assert len(hashes) == 5


def test_describe_states_the_exact_rules():
    lines = T.describe(spec("momentum", stop_atr=1.5, target_r=0.5))
    text = " ".join(lines)
    assert len(lines) == 5
    assert "1.5 x ATR over the last 4 bars" in text and "Stop 1.5 x ATR(14)" in text and "0.5 x the stop" in text
    assert "London morning" in text and "20:00 London" in text
    assert "Momentum (lookback bars 4" in T.short_name(spec("momentum"))


# --- families on hand-built bars ------------------------------------------------------------------------------


def test_breakout_long_with_hand_checked_stop_target_and_one_trade_a_day():
    bars = flat()
    set_bar(bars, "2025-01-08 02:00", 1000, 1002.5, 1001.5, 1002)    # Asian session (and outside the 16-bar lookback of 08:00): ignored
    set_bar(bars, "2025-01-08 08:00", 1000, 1002.5, 1001.5, 1002)    # first London breakout of the day
    set_bar(bars, "2025-01-08 09:30", 1000, 1003.5, 1002.5, 1003)    # second one the same day: ignored
    proposals = T.generate(bars, spec("breakout"), "C1")
    assert len(proposals) == 1
    p = proposals[0]
    assert p.direction == "long" and p.signal_time == pd.Timestamp("2025-01-08 08:00", tz="UTC")
    assert p.stop_price == pytest.approx(1002 - 2 * ATR_AFTER_JUMP)
    assert p.take_profit_price == pytest.approx(1002 + 2 * ATR_AFTER_JUMP)
    assert p.exit_at == pd.Timestamp("2025-01-08 20:00", tz="UTC")


def test_breakout_short_mirror():
    bars = flat()
    set_bar(bars, "2025-01-09 10:00", 1000, 998.5, 997.5, 998)       # TR = max(1, 1.5, 2.5) = 2.5
    p, = T.generate(bars, spec("breakout", target_r=2.0), "C1")
    assert p.direction == "short"
    assert p.stop_price == pytest.approx(998 + 2 * ATR_AFTER_JUMP)
    assert p.take_profit_price == pytest.approx(998 - 4 * ATR_AFTER_JUMP)


def test_session_bounds_use_the_bar_open_time():
    bars = flat()
    set_bar(bars, "2025-01-08 11:00", 1000, 1002.5, 1001.5, 1002)    # London window is 07:00-11:00: 11:00 is out
    assert T.generate(bars, spec("breakout"), "C1") == []
    set_bar(bars, "2025-01-09 10:45", 1000, 1002.5, 1001.5, 1002)    # the last bar inside
    assert [p.signal_time for p in T.generate(bars, spec("breakout"), "C1")] == [pd.Timestamp("2025-01-09 10:45", tz="UTC")]


def test_range_breakout_needs_a_complete_asian_range():
    bars = flat()
    set_bar(bars, "2025-01-08 08:00", 1000, 1001.5, 1000.5, 1001)    # above the Asian high 1000.5
    p, = T.generate(bars, spec("range_breakout"), "C1")
    assert p.direction == "long" and p.signal_time == pd.Timestamp("2025-01-08 08:00", tz="UTC")
    # 12 of the 28 range bars missing leaves 16 < 20: no range, no trade
    gap = (bars["time_utc"] >= pd.Timestamp("2025-01-08 00:00", tz="UTC")) & \
          (bars["time_utc"] < pd.Timestamp("2025-01-08 03:00", tz="UTC"))
    assert T.generate(bars[~gap].reset_index(drop=True), spec("range_breakout"), "C1") == []


def test_reversal_uses_the_previous_completed_day():
    bars = flat()
    set_bar(bars, "2025-01-08 08:00", 1000, 1000.5, 999.0, 1000.0)   # below yesterday's low 999.5, closes back above
    p, = T.generate(bars, spec("reversal"), "C1")
    assert p.direction == "long"
    set_bar(bars, "2025-01-09 08:00", 1000, 1001.0, 999.5, 1000.0)   # above yesterday's high 1000.5, closes back below
    directions = [p.direction for p in T.generate(bars, spec("reversal"), "C1")]
    assert directions == ["long", "short"]


def test_momentum_threshold_boundary():
    bars = flat()
    set_bar(bars, "2025-01-08 08:00", 1000, 1002.5, 1001.5, 1002)    # moved 2 over 4 bars; ATR = 15.5/14
    assert len(T.generate(bars, spec("momentum"), "C1")) == 1                    # 1.5 x 1.107 = 1.66 < 2
    assert T.generate(bars, spec("momentum", params={"lookback_bars": 4, "threshold_atr": 2.0}), "C1") == []  # 2.21 > 2


def rising(weekdays: int = 40, step: float = 1.0) -> pd.DataFrame:
    """Each New York trading day (ends 22:00 UTC in winter) one level higher (or lower with a negative step)."""
    bars = flat(weekdays=weekdays)
    ny_day = (bars["time_utc"].dt.tz_convert("America/New_York") + pd.Timedelta(hours=7)).dt.date
    k = ny_day.map({d: i for i, d in enumerate(sorted(set(ny_day)))}).astype(float)
    shift = k * step
    for col in ("open", "high", "low", "close"):
        bars[col] = bars[col] + shift
    return bars


def test_pullback_buys_in_an_uptrend_only():
    up = rising()
    day = "2025-02-26"
    level = float(up.loc[up["time_utc"] == pd.Timestamp(f"{day} 07:30", tz="UTC"), "close"].iloc[0])
    set_bar(up, f"{day} 07:45", level, level + 0.5, level - 1.5, level - 1.0)   # dips below the average
    set_bar(up, f"{day} 08:00", level, level + 1.0, level - 0.5, level + 0.5)   # closes back above it
    p, = [p for p in T.generate(up, spec("pullback"), "C1") if p.signal_time.date().isoformat() == day]
    assert p.direction == "long" and p.signal_time == pd.Timestamp(f"{day} 08:00", tz="UTC")
    down = rising(step=-1.0)
    set_bar(down, f"{day} 07:45", 990, 990.5, 988.5, 989)
    set_bar(down, f"{day} 08:00", 990, 991, 989.5, 990.5)
    assert all(p.direction == "short" for p in T.generate(down, spec("pullback"), "C1"))


def test_trend_filter_with_and_against():
    up = rising()
    day = "2025-02-26"
    level = float(up.loc[up["time_utc"] == pd.Timestamp(f"{day} 07:45", tz="UTC"), "close"].iloc[0])
    set_bar(up, f"{day} 08:00", level, level + 2.5, level + 1.5, level + 2)
    found = lambda s: [p for p in T.generate(up, s, "C1") if p.signal_time.date().isoformat() == day]
    assert [p.direction for p in found(spec("breakout", trend_filter="with"))] == ["long"]
    assert found(spec("breakout", trend_filter="against")) == []


def test_volatility_filter_drops_only_the_named_regime():
    bars = random_walk()
    every = T.scan(bars, spec("breakout"))
    calm = T.scan(bars, spec("breakout", volatility_filter="exclude_low"))
    wild = T.scan(bars, spec("breakout", volatility_filter="exclude_high"))
    assert (every["vol_percentile"] < 1 / 3).any() and (every["vol_percentile"] > 2 / 3).any()
    assert not (calm["vol_percentile"] < 1 / 3).any() and not (wild["vol_percentile"] > 2 / 3).any()
    assert len(calm) < len(every) and len(wild) < len(every)


# --- no look-ahead -----------------------------------------------------------------------------------------------


LOOKAHEAD_SPECS = [spec("breakout"), spec("breakout", session="new_york", trend_filter="against"),
                   spec("range_breakout"), spec("pullback"), spec("reversal", session="asia"),
                   spec("momentum", volatility_filter="exclude_low"),
                   spec("momentum", session="new_york", trend_filter="with", volatility_filter="exclude_high")]


@pytest.mark.parametrize("s", LOOKAHEAD_SPECS, ids=lambda s: T.short_name(s))
def test_no_signal_changes_when_later_data_is_removed_or_changed(s):
    bars = random_walk()
    full = T.generate(bars, s, "C1")
    assert len(full) > 10, "the test needs signals to compare"
    for cut in (int(len(bars) * f) for f in (0.6, 0.8, 0.95)):
        part = bars.iloc[:cut]
        last = part["time_utc"].iloc[-1]
        expected = [(p.signal_time, p.direction, p.stop_price, p.take_profit_price) for p in full if p.signal_time <= last]
        got = [(p.signal_time, p.direction, p.stop_price, p.take_profit_price) for p in T.generate(part, s, "C1")]
        assert got == expected
        # a wild change to everything after the cut can't move an earlier signal either
        changed = bars.copy()
        changed.loc[cut:, ["open", "high", "low", "close"]] *= 1.3
        again = [(p.signal_time, p.direction, p.stop_price, p.take_profit_price) for p in T.generate(changed, s, "C1")
                 if p.signal_time <= last]
        assert again == expected


def test_bars_must_be_m15_utc_and_sorted():
    bars = flat()
    with pytest.raises(T.TemplateError, match="sorted"):
        T.scan(bars.iloc[::-1], spec("breakout"))
    with pytest.raises(T.TemplateError, match="M15"):
        T.scan(pd.concat([bars, bars.assign(time_utc=bars["time_utc"] + pd.Timedelta(minutes=5))])
               .sort_values("time_utc").reset_index(drop=True), spec("breakout"))
    assert T.generate(bars.iloc[0:0], spec("breakout"), "C1") == []


def test_a_bar_that_signals_both_ways_gives_no_trade():
    bars = flat()
    # trades below yesterday's low (999.5) AND above its high (1000.5), closes back inside: buy and sell both fire,
    # and the order inside the bar is unknown, so no trade that day
    set_bar(bars, "2025-01-08 08:00", 1000, 1001.0, 999.0, 1000.0)
    assert [p for p in T.generate(bars, spec("reversal"), "C1") if p.signal_time.date().isoformat() == "2025-01-08"] == []
    set_bar(bars, "2025-01-09 08:00", 1000, 1000.5, 998.5, 1000.0)    # only the low (now 999.0) is broken: a buy
    assert [p.direction for p in T.generate(bars, spec("reversal"), "C1")] == ["long"]
