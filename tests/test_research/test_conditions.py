"""Market-condition labels (no look-ahead, hand-calculated), evidence thresholds, break-even win rate."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketlab.research import conditions as cd


def _daily_bars(closes: list[float], start: str = "2024-01-01") -> pd.DataFrame:
    """One M15 bar per calendar day at 12:00 UTC, so each daily bar equals that bar."""
    t = pd.date_range(f"{start} 12:00", periods=len(closes), freq="1D", tz="UTC")
    c = np.array(closes, dtype=float)
    return pd.DataFrame({"time_utc": t, "open": c, "high": c + 0.5, "low": c - 0.5, "close": c})


def _trade(signal: str, direction: str = "long", r: float = 1.0) -> dict:
    s = pd.Timestamp(signal, tz="UTC")
    return {"signal_time": s, "entry_time": s + pd.Timedelta(minutes=15), "direction": direction,
            "r_multiple": r, "net_pnl": r * 10}


def test_trend_strength_by_hand() -> None:
    # closes 1..30: TR = max(1, |h - prev c| = 1.5, |l - prev c| = 0.5) = 1.5, so ATR(14) = 1.5.
    # After day 20 (close 20): average of closes 1..20 = 10.5, strength = (20 - 10.5) / 1.5 = 6.333
    ctx = cd.daily_context(_daily_bars(list(range(1, 31))))
    assert ctx["trend_strength"].iloc[19] == pytest.approx(9.5 / 1.5)
    assert np.isnan(ctx["trend_strength"].iloc[18])            # day 19: fewer than 20 closes, no value


def test_labels_use_only_days_complete_before_the_decision() -> None:
    bars = _daily_bars(list(range(1, 31)))
    trades = pd.DataFrame([_trade("2024-01-25 14:00"), _trade("2024-01-25 14:00", "short")])
    first = cd.label_entry_conditions(trades, bars)
    assert first["trend_alignment"].tolist() == ["With a strong trend", "Against a strong trend"]

    future = bars.copy()
    later = future["time_utc"] >= pd.Timestamp("2024-01-25 14:15", tz="UTC")
    future.loc[later, ["open", "high", "low", "close"]] = 1.0          # the market collapses afterwards
    again = cd.label_entry_conditions(trades, future)
    assert again[["trend_alignment", "volatility"]].equals(first[["trend_alignment", "volatility"]])

    early = cd.label_entry_conditions(pd.DataFrame([_trade("2024-01-05 14:00")]), bars)
    assert early["trend_alignment"].tolist() == ["No trend data yet"]
    assert early["volatility"].tolist() == ["Not enough history"]


@pytest.mark.parametrize("strength, direction, label", [
    (1.0, "long", "With a strong trend"), (0.99, "long", "With a mild trend"), (0.0, "long", "With a mild trend"),
    (-0.5, "long", "Against a mild trend"), (-1.0, "long", "Against a strong trend"),
    (-1.2, "short", "With a strong trend"), (0.3, "short", "Against a mild trend"), (float("nan"), "long", "No trend data yet"),
])
def test_trend_labels(strength, direction, label) -> None:
    assert cd._trend_label(strength, direction) == label


@pytest.mark.parametrize("pct, label", [(0.0, "Low volatility"), (0.33, "Low volatility"), (0.5, "Normal volatility"),
                                        (0.67, "High volatility"), (float("nan"), "Not enough history")])
def test_volatility_labels(pct, label) -> None:
    assert cd._vol_label(pct) == label


def _labelled(bad_n: int, bad_r: list[float], good_n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    rows = [{"r_multiple": bad_r[i % len(bad_r)], "volatility": "High volatility"} for i in range(bad_n)]
    rows += [{"r_multiple": float(x), "volatility": "Low volatility"} for x in rng.choice([1.5, -1.0], good_n)]
    df = pd.DataFrame(rows)
    df["net_pnl"] = df["r_multiple"] * 10
    df["direction"] = "long"
    for f in ("trend_alignment", "weekday", "entry_hour"):
        df[f] = "same"
    return df


def test_reliable_weakness_becomes_a_finding_and_a_proposal() -> None:
    labelled = _labelled(40, [-1.0, -1.0, -1.0, 0.5])                   # mean -0.625 R, consistently
    [finding] = cd.findings(labelled, "TEST")
    assert finding.kind == "weakness" and finding.condition == "High volatility" and finding.stats["ci_high"] < 0
    assert "99%" in finding.text
    [proposal] = cd.proposals(labelled, [finding])
    assert proposal.in_sample_after["trades"] == 60 and "new, separate experimental version" in proposal.test_plan[0]


def test_too_few_trades_or_a_range_crossing_zero_gives_no_finding() -> None:
    assert cd.findings(_labelled(20, [-1.0, -1.0, -1.0, 0.5]), "TEST") == []        # below 30 trades
    mixed = _labelled(40, [1.5, -1.0, -1.0, 0.4])                                   # mean -0.025: could be luck
    assert all(f.condition != "High volatility" for f in cd.findings(mixed, "TEST"))


def test_breakeven_win_rate_by_hand() -> None:
    assert cd.breakeven_win_rate(50.0, -100.0) == pytest.approx(2 / 3)    # 100 / (50 + 100)
    assert cd.breakeven_win_rate(150.0, -100.0) == pytest.approx(0.4)
    assert cd.breakeven_win_rate(None, -1.0) is None and cd.breakeven_win_rate(10.0, 0.0) is None


def test_the_unfinished_day_is_never_used() -> None:
    """Decided at 11:00 UTC on 25 Jan: that day's own bar (12:00) comes later, and its day ends 22:00 UTC.
    Changing it must not change the label; only days that ended before 11:00 may count."""
    bars = _daily_bars(list(range(1, 31)))
    trades = pd.DataFrame([_trade("2024-01-25 10:45")])            # decision = bar close at 11:00
    first = cd.label_entry_conditions(trades, bars)
    changed = bars.copy()
    changed.loc[changed["time_utc"] >= pd.Timestamp("2024-01-25 11:00", tz="UTC"), ["open", "high", "low", "close"]] = 0.0   # flips the trend
    again = cd.label_entry_conditions(trades, changed)
    assert again[["trend_alignment", "volatility"]].equals(first[["trend_alignment", "volatility"]])
    ctx = cd.daily_context(bars)
    used = ctx[pd.to_datetime(ctx["end_utc"], utc=True) <= pd.Timestamp("2024-01-25 11:00", tz="UTC")].iloc[-1]
    assert cd._trend_label(used["trend_strength"], "long") == first["trend_alignment"].iloc[0]
