"""Research intelligence: in which market conditions does a strategy win or lose?

What this file does
-------------------
1. `label_entry_conditions()` describes the market at the moment each trade was decided, using ONLY
   daily bars that were complete by then (no look-ahead):
     - trend alignment: is the trade with or against the recent trend, and how strong is that trend?
       trend strength = (last daily close - 20-day average close) / daily ATR(14)
     - volatility: is today's daily ATR(14) low, normal or high compared with the previous 250 days?
     - weekday and entry hour (London clock).
   The thresholds below are fixed in code BEFORE any analysis, so they can't be tuned to results.
2. `condition_table()` gives, per condition, trades, win rate, average R, a 95% interval for it, net
   profit and profit factor.
3. `findings()` turns those numbers into plain-English statements, but only where the evidence is
   strong enough: at least MIN_TRADES trades, and a 99% interval for the average R that lies wholly
   below (a weakness) or wholly above (a strength) zero. `leanings()` lists the rest that point one way
   without that evidence, clearly marked as not proven.
4. `proposals()` turns each weakness into a testable research idea: "skip trades in this condition".
   The in-sample effect is shown as the REASON for the idea, never as evidence that it works: that
   needs a new strategy version tested on data it was not found on.

Discovery uses development-period runs only, so the validation period stays out-of-sample.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
import pandas as pd

from marketlab.analysis.daily import build_daily_bars, daily_true_range
from marketlab.research.validation import bootstrap_ci

TREND_DAYS = 20
ATR_DAYS = 14
VOL_LOOKBACK_DAYS = 250
VOL_MIN_HISTORY = 60
STRONG_TREND = 1.0          # |trend strength| at or above 1 daily ATR counts as a strong trend
MIN_TRADES = 30             # fewest trades in a condition before any statement is made about it
FINDING_LEVEL = 0.99        # stricter than 95%: about 20 conditions are checked per strategy, so at 95% one
                            # would look "significant" by chance alone
LONDON = "Europe/London"

FEATURES = {
    "trend_alignment": "Trend at entry",
    "volatility": "Volatility at entry",
    "weekday": "Weekday",
    "entry_hour": "Entry hour (London)",
}
EXPLANATIONS = {
    "trend_alignment": "Whether the trade went the same way as the recent daily trend (20-day average), and how far "
                       "price was from that average, measured in typical daily moves (ATR).",
    "volatility": "How much gold was moving per day, compared with the previous year: low, normal or high.",
    "weekday": "The day of the week the trade was opened (London time).",
    "entry_hour": "The hour the trade was opened, on the London clock.",
}
TREND_ORDER = ["With a strong trend", "With a mild trend", "Against a mild trend", "Against a strong trend",
               "No trend data yet"]
VOL_ORDER = ["Low volatility", "Normal volatility", "High volatility", "Not enough history"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# --- daily context, known at the end of each completed day -------------------------------------------------


def daily_context(bars: pd.DataFrame) -> pd.DataFrame:
    """One row per completed trading day: what was known when it ended (its `end_utc`)."""
    daily = build_daily_bars(bars[["time_utc", "open", "high", "low", "close"]])
    if daily.empty:
        return pd.DataFrame(columns=["end_utc", "trend_strength", "vol_percentile", "close", "average", "atr"])
    atr = daily_true_range(daily).rolling(ATR_DAYS, min_periods=ATR_DAYS).mean()
    sma = daily["close"].rolling(TREND_DAYS, min_periods=TREND_DAYS).mean()
    strength = (daily["close"] - sma) / atr
    values = atr.to_numpy(float)
    pct = np.full(len(values), np.nan)
    for i in range(len(values)):
        if np.isnan(values[i]):
            continue
        history = values[max(0, i - VOL_LOOKBACK_DAYS):i]
        history = history[~np.isnan(history)]
        if len(history) >= VOL_MIN_HISTORY:
            pct[i] = float((history < values[i]).mean())   # share of the previous days with a smaller ATR
    return pd.DataFrame({"end_utc": daily["end_utc"].to_numpy(), "trend_strength": strength.to_numpy(float),
                         "vol_percentile": pct, "close": daily["close"].to_numpy(float),
                         "average": sma.to_numpy(float), "atr": atr.to_numpy(float)})


def _trend_label(strength: float, direction: str) -> str:
    if strength is None or np.isnan(strength):
        return "No trend data yet"
    signed = strength if direction == "long" else -strength
    if signed >= STRONG_TREND:
        return "With a strong trend"
    if signed >= 0:
        return "With a mild trend"
    if signed > -STRONG_TREND:
        return "Against a mild trend"
    return "Against a strong trend"


def _vol_label(pct: float) -> str:
    if pct is None or np.isnan(pct):
        return "Not enough history"
    if pct < 1 / 3:
        return "Low volatility"
    if pct > 2 / 3:
        return "High volatility"
    return "Normal volatility"


def label_entry_conditions(trades: pd.DataFrame, bars: pd.DataFrame, bar_minutes: int = 15) -> pd.DataFrame:
    """The trades with condition columns added. The decision moment is the signal bar's close."""
    out = trades.copy()
    if out.empty:
        for col in FEATURES:
            out[col] = pd.Series(dtype=str)
        return out
    context = daily_context(bars)
    decided = pd.to_datetime(out["signal_time"], utc=True) + pd.Timedelta(minutes=bar_minutes)
    ends = pd.to_datetime(context["end_utc"], utc=True)
    known = ends.searchsorted(decided, side="right") - 1          # last day that ended at or before the decision
    strengths = [context["trend_strength"].iloc[k] if k >= 0 else np.nan for k in known]
    pcts = [context["vol_percentile"].iloc[k] if k >= 0 else np.nan for k in known]
    out["trend_alignment"] = [_trend_label(s, d) for s, d in zip(strengths, out["direction"])]
    out["volatility"] = [_vol_label(p) for p in pcts]
    entry_london = pd.to_datetime(out["entry_time"], utc=True).dt.tz_convert(LONDON)
    out["weekday"] = entry_london.dt.day_name()
    out["entry_hour"] = entry_london.dt.strftime("%H:00")
    return out


# --- statistics per condition -----------------------------------------------------------------------------------


def _stats(group: pd.DataFrame) -> dict[str, Any]:
    net = group["net_pnl"].astype(float)
    wins, losses = net[net > 0], net[net < 0]
    lo, hi = bootstrap_ci(group["r_multiple"].astype(float).tolist())
    return {"trades": int(len(group)), "win_rate": float((net > 0).mean()) if len(group) else None,
            "mean_r": float(group["r_multiple"].mean()) if len(group) else None, "ci_low": lo, "ci_high": hi,
            "net_profit": float(net.sum()),
            "profit_factor": float(wins.sum() / abs(losses.sum())) if losses.sum() < 0 else None}


def _order(feature: str, values: list[str]) -> list[str]:
    if feature == "trend_alignment":
        return [v for v in TREND_ORDER if v in values]
    if feature == "volatility":
        return [v for v in VOL_ORDER if v in values]
    if feature == "weekday":
        return [v for v in WEEKDAYS if v in values]
    return sorted(values)


def condition_table(labelled: pd.DataFrame, feature: str) -> pd.DataFrame:
    rows = []
    for value in _order(feature, list(labelled[feature].dropna().unique())):
        rows.append({"condition": value, **_stats(labelled[labelled[feature] == value])})
    return pd.DataFrame(rows, columns=["condition", "trades", "win_rate", "mean_r", "ci_low", "ci_high",
                                       "net_profit", "profit_factor"])


def breakeven_win_rate(average_win: Optional[float], average_loss: Optional[float]) -> Optional[float]:
    """The win rate at which wins and losses cancel out: |avg loss| / (avg win + |avg loss|).

    Example: average win 50, average loss -100 -> 100 / 150 = 66.7%. Below that win rate the strategy loses.
    """
    if average_win is None or average_loss is None or average_win <= 0 or average_loss >= 0:
        return None
    return abs(average_loss) / (average_win + abs(average_loss))


# --- findings and proposals -----------------------------------------------------------------------------------------


@dataclass
class Finding:
    strategy: str
    feature: str
    condition: str
    kind: str                 # "weakness" or "strength"
    stats: dict[str, Any]
    rest: dict[str, Any]      # the same numbers for every other trade of the run
    text: str


@dataclass
class Proposal:
    strategy: str
    title: str
    hypothesis: str
    change: str
    based_on: Finding
    in_sample_after: dict[str, Any]
    test_plan: list[str] = field(default_factory=list)


def findings(labelled: pd.DataFrame, strategy: str, min_trades: int = MIN_TRADES) -> list[Finding]:
    """Statements backed by enough trades and an interval that excludes zero. Weaknesses first."""
    found: list[Finding] = []
    for feature, name in FEATURES.items():
        if labelled[feature].nunique() < 2:
            continue                                            # e.g. a strategy that always enters at 08:00
        for row in condition_table(labelled, feature).itertuples(index=False):
            if row.trades < min_trades or row.ci_low is None:
                continue
            group = labelled[labelled[feature] == row.condition]
            lo, hi = bootstrap_ci(group["r_multiple"].astype(float).tolist(), level=FINDING_LEVEL)
            row = row._replace(ci_low=lo, ci_high=hi)
            rest = _stats(labelled[labelled[feature] != row.condition])
            if row.ci_high < 0:
                kind = "weakness"
                text = (f"{strategy} loses in “{row.condition.lower()}” conditions: {row.trades} trades, win rate "
                        f"{row.win_rate:.0%}, average {row.mean_r:+.2f} R per trade (95% range {row.ci_low:+.2f} to "
                        f"{row.ci_high:+.2f} R at 99%, wholly below zero). Its other trades averaged {rest['mean_r']:+.2f} R.")
            elif row.ci_low > 0:
                kind = "strength"
                text = (f"{strategy} wins in “{row.condition.lower()}” conditions: {row.trades} trades, win rate "
                        f"{row.win_rate:.0%}, average {row.mean_r:+.2f} R per trade (95% range {row.ci_low:+.2f} to "
                        f"{row.ci_high:+.2f} R at 99%, wholly above zero). Its other trades averaged {rest['mean_r']:+.2f} R.")
            else:
                continue
            found.append(Finding(strategy, feature, row.condition, kind, row._asdict(), rest, text))
    found.sort(key=lambda f: (f.kind != "weakness", f.stats["mean_r"]))
    return found


def leanings(labelled: pd.DataFrame, min_trades: int = MIN_TRADES, gap_r: float = 0.05) -> list[dict[str, Any]]:
    """Conditions with enough trades whose average R differs from the rest by at least `gap_r`, but without
    the evidence for a finding. Shown as 'not proven', never acted on."""
    out = []
    for feature in FEATURES:
        if labelled[feature].nunique() < 2:
            continue
        for row in condition_table(labelled, feature).itertuples(index=False):
            if row.trades < min_trades:
                continue
            rest = _stats(labelled[labelled[feature] != row.condition])
            if rest["mean_r"] is None or abs(row.mean_r - rest["mean_r"]) < gap_r:
                continue
            out.append({"feature": feature, "condition": row.condition, "trades": row.trades, "mean_r": row.mean_r,
                        "rest_mean_r": rest["mean_r"], "ci_low": row.ci_low, "ci_high": row.ci_high,
                        "direction": "worse" if row.mean_r < rest["mean_r"] else "better"})
    return sorted(out, key=lambda x: x["mean_r"] - x["rest_mean_r"])


def proposals(labelled: pd.DataFrame, found: list[Finding]) -> list[Proposal]:
    """One testable idea per weakness: skip that condition. Only where trades would remain to test."""
    out = []
    for f in found:
        if f.kind != "weakness" or f.rest["trades"] < MIN_TRADES:
            continue
        kept = labelled[labelled[f.feature] != f.condition]
        out.append(Proposal(
            strategy=f.strategy,
            title=f"{f.strategy} without “{f.condition.lower()}” trades",
            hypothesis=(f"{f.strategy} does better if it skips trades when {FEATURES[f.feature].lower()} is "
                        f"“{f.condition.lower()}”."),
            change=f"Add one rule: no trade when {FEATURES[f.feature].lower()} = “{f.condition.lower()}”. "
                   "Everything else stays exactly as approved.",
            based_on=f, in_sample_after=_stats(kept),
            test_plan=[
                "Create it as a new, separate experimental version; the approved version is not changed.",
                "The condition is decided only from data complete before each trade (as here).",
                "Judge it on the validation period, which was not used to find this idea, with full costs.",
                "Compare it with the approved version on the same data; record every result, good or bad.",
                "Only you can approve it; the final holdout stays untouched until then.",
            ],
        ))
    return out
