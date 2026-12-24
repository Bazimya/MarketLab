"""Analysis of actual trading outcomes (stage 9), split by the owner's decision of 2026-12-24.

Live trading happens inside the forward holdout (config/research.yaml). Results totals by strategy are exactly what
the final evaluation judges once, at the end, so they are split off:

1. `execution()` - shown now. How the owner's trading compared with the plan and with the research's assumptions:
   tickets followed, timing against the tested window, time exits, volume/stop/target changes, fills against the
   expected fill (the research's slippage assumption is already inside that expected fill), risk taken against the
   configured limit, commission and swap actually charged against the settings, typing checks, and how many recorded
   opportunities were taken. No profit, win rate or R appears here.
2. `results()` - SEALED. Per strategy: closed trades, wins, win rate, net result, average R with a 95% bootstrap range,
   and whether there are enough trades to say anything. `seal_state()` says whether it may be shown:
     - after the holdout's end date (the forward test is over), or
     - after the owner deliberately opens it early with the exact sentence EARLY_OPEN_CONFIRMATION and a reason;
       `open_early()` records that permanently as a holdout event ("accessed"), visible on the Holdout log page.
   If a strategy is later changed after seeing these results, CLAUDE.md Rule 8 applies (contaminated holdout).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

import numpy as np
import pandas as pd

from marketlab.research.validation import bootstrap_ci

EARLY_OPEN_CONFIRMATION = "I am opening the live results before the final evaluation"
EARLY_OPEN_TAG = "live trading results opened early"
FILL_TOLERANCE = 0.005               # half a price step: smaller averages are rounding, not worse fills
MIN_TRADES = 30                     # the research's own minimum (config/research.yaml) is passed in where known


# --- the seal ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Seal:
    sealed: bool
    reason: str


def seal_state(events: pd.DataFrame, holdout_start: date, holdout_end: date, today: date) -> Seal:
    if today > holdout_end:
        return Seal(False, f"The forward test ended on {holdout_end:%d %b %Y}.")
    if events is not None and not events.empty:
        mine = events[(events["event_type"] == "accessed") & (events["holdout_start"] == holdout_start.isoformat())
                      & (events["holdout_end"] == holdout_end.isoformat())
                      & events["reason"].astype(str).str.startswith(EARLY_OPEN_TAG)]
        if not mine.empty:
            first = mine.iloc[0]
            return Seal(False, f"Opened early on {str(first['occurred_at'])[:10]} (holdout event {first['event_id']}): "
                               f"{str(first['reason'])[len(EARLY_OPEN_TAG) + 2:]}")
    return Seal(True, f"Sealed until the forward test ends on {holdout_end:%d %b %Y}, so the strategies are judged "
                      "once, at the end, not trade by trade.")


class OpenRefused(ValueError):
    pass


def open_early(registry, holdout_start: date, holdout_end: date, confirmation: str, reason: str) -> int:
    """Record the deliberate early opening as a permanent holdout event. Returns the event id."""
    if confirmation.strip() != EARLY_OPEN_CONFIRMATION:
        raise OpenRefused(f"Type the sentence exactly: '{EARLY_OPEN_CONFIRMATION}'.")
    if not reason.strip():
        raise OpenRefused("Give a reason; it is kept permanently with the event.")
    return registry.record_holdout_event("accessed", holdout_start, holdout_end, f"{EARLY_OPEN_TAG}: {reason.strip()}")


# --- execution quality (shown now) -------------------------------------------------------------------------------------


def _mean(values: list[float]) -> Optional[float]:
    return float(np.mean(values)) if values else None


def execution(items: list[tuple[dict[str, Any], dict[str, Any]]], opportunities: pd.DataFrame, max_risk_percent: float,
              commission_configured: bool, swap_free: bool) -> dict[str, Any]:
    """Facts about how the trading was done. Contains no profit, win rate or R."""
    trades = [t for t, _ in items]
    reviews = [r for _, r in items]
    linked = [(t, r) for t, r in items if r.get("fill_vs_ticket") is not None]
    windowed = [r for r in reviews if r.get("opened_in_window") is not None]
    closed = [t for t, r in items if r.get("closed")]
    fills = [r["fill_vs_ticket"] for _, r in linked]
    risks = [r["risk_percent_of_balance"] for _, r in linked if r.get("risk_percent_of_balance") is not None]
    commission = float(sum(float(t.get("commission") or 0) for t in closed))
    swap = float(sum(float(t.get("swap") or 0) for t in closed))
    notes = [n for r in reviews for n in r["notes"]]
    out: dict[str, Any] = {
        "trades": len(trades), "closed": len(closed), "open": len(trades) - len(closed),
        "from_ticket": len(linked), "without_ticket": len(trades) - len(linked),
        "in_window": sum(1 for r in windowed if r["opened_in_window"]), "window_known": len(windowed),
        "held_past_exit": sum(1 for n in notes if n.startswith("Held past")),
        "volume_changed": sum(1 for n in notes if n.startswith("Volume ")),
        "stop_changed": sum(1 for n in notes if n.startswith("The stop differs")),
        "target_changed": sum(1 for n in notes if n.startswith("The take profit differs")),
        "no_stop": sum(1 for n in notes if n.startswith("No stop loss")),
        "typing_checks": sum(1 for n in notes if "differs from the typed prices" in n),
        "fill_mean": _mean(fills), "fill_worst": max(fills) if fills else None,
        "fill_money": float(sum(r["fill_vs_ticket_money"] for _, r in linked)),
        "risk_mean": _mean(risks), "risk_max": max(risks) if risks else None,
        "risk_over_limit": sum(1 for x in risks if x > max_risk_percent * 1.05),
        "commission": commission, "swap": swap, "warnings": [],
    }
    passed = opportunities[opportunities["checks_passed"] == 1] if not opportunities.empty else opportunities
    used_setups = {(t.get("strategy"), r.get("setup_id")) for t, r in items}
    out["opportunities"] = int(len(passed))
    out["opportunities_taken"] = int(sum(1 for _, o in passed.iterrows() if (o["strategy"], o["setup_id"]) in used_setups)
                                     ) if len(passed) else 0
    if out["fill_mean"] is not None and out["fill_mean"] > FILL_TOLERANCE:
        out["warnings"].append(f"On average you filled {out['fill_mean']:.2f} per ounce worse than the ticket expected, "
                               "which already allowed for the research's slippage. Real costs are higher than "
                               "assumed; the research results would be worse with these fills.")
    if commission < 0 and not commission_configured:
        out["warnings"].append(f"MT5 charged {abs(commission):.2f} USD commission, but the settings assume no "
                               "commission. The research costs are understated; the settings need updating "
                               "(a recorded decision).")
    if swap != 0 and swap_free:
        out["warnings"].append(f"MT5 charged or paid {swap:+.2f} USD swap on a swap-free account. Check the account "
                               "type with the broker.")
    if out["risk_over_limit"]:
        out["warnings"].append(f"{out['risk_over_limit']} trade(s) risked more than the configured "
                               f"{max_risk_percent:g}% of the ticket's balance.")
    if out["no_stop"]:
        out["warnings"].append(f"{out['no_stop']} trade(s) had no stop loss.")
    return out


# --- results (sealed) ----------------------------------------------------------------------------------------------------------


def results(items: list[tuple[dict[str, Any], dict[str, Any]]], min_trades: int = MIN_TRADES) -> pd.DataFrame:
    """Per strategy, closed trades only. Call only when the seal allows it."""
    rows = []
    closed = [(t, r) for t, r in items if r.get("closed")]
    groups: dict[str, list] = {}
    for t, r in closed:
        groups.setdefault(t.get("strategy") if t.get("strategy") and not pd.isna(t.get("strategy"))
                          else "No strategy", []).append((t, r))
    if closed:
        groups["All trades"] = closed
    for name, part in groups.items():
        nets = [r["net"] for _, r in part]
        rs = [r["r_multiple"] for _, r in part if r.get("r_multiple") is not None]
        lo, hi = bootstrap_ci(rs) if len(rs) >= 2 else (None, None)
        rows.append({"group": name, "trades": len(part), "wins": sum(1 for x in nets if x > 0),
                     "win_rate": sum(1 for x in nets if x > 0) / len(part), "net": float(sum(nets)),
                     "mean_r": _mean(rs), "ci_low": lo, "ci_high": hi, "trades_with_r": len(rs),
                     "enough": len(part) >= min_trades})
    return pd.DataFrame(rows, columns=["group", "trades", "wins", "win_rate", "net", "mean_r", "ci_low", "ci_high",
                                       "trades_with_r", "enough"])
