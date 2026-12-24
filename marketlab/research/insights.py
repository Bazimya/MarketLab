"""Research intelligence across experiments: the strategy scoreboard and winners-versus-losers analysis.

Everything here reads numbers the engine already recorded (or the trade list it wrote); the only new
arithmetic is sums and averages over those trades, each tested by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd

from marketlab.research import catalog
from marketlab.research.conditions import breakeven_win_rate

COST_KEYS = ("total_spread_cost", "total_slippage_cost", "total_commission")


def total_costs(metrics: dict[str, Any]) -> Optional[float]:
    """Spread + slippage + commission − swap (swap is a credit when positive), as the engine defines costs."""
    if not all(k in metrics for k in COST_KEYS):
        return None
    return float(sum(metrics[k] for k in COST_KEYS) - metrics.get("total_swap", 0.0))


@dataclass
class ScoreRow:
    strategy: str
    experiment: catalog.ExperimentGroup
    run: dict[str, Any]
    metrics: dict[str, Any]
    verdict: Optional[str]
    breakeven_win_rate: Optional[float]
    total_costs: Optional[float]


def scoreboard(groups: list[catalog.ExperimentGroup]) -> list[ScoreRow]:
    """Per strategy version, its latest full validation, judged on the validation period at base costs.

    That run is out-of-sample (the strategy was fixed before it was seen), so strategies are compared on it.
    """
    rows: dict[str, ScoreRow] = {}
    for g in groups:                                   # newest first
        if g.kind != catalog.KIND_VALIDATION or g.headline is None or g.strategy in rows:
            continue
        m = g.headline.get("metrics") or {}
        rows[g.strategy] = ScoreRow(g.strategy, g, g.headline, m, g.verdict,
                                    breakeven_win_rate(m.get("average_win"), m.get("average_loss")), total_costs(m))
    return sorted(rows.values(), key=lambda r: r.strategy)


def development_run(group: catalog.ExperimentGroup) -> Optional[dict[str, Any]]:
    """The run used for discovery: the full development period at base costs."""
    return next((m for m in group.members if catalog.role(m) == "Development period, full"), None)


def winners_vs_losers(trades: pd.DataFrame) -> pd.DataFrame:
    """Side by side: how winning and losing trades differed (count, average result, R, holding time, exits)."""
    rows = []
    net = trades["net_pnl"].astype(float)
    for name, part in (("Winning trades", trades[net > 0]), ("Losing trades", trades[net < 0])):
        holding = pd.to_timedelta(part["holding"]).dt.total_seconds() / 3600 if len(part) else pd.Series(dtype=float)
        exits = part["exit_reason"].value_counts(normalize=True) if len(part) else pd.Series(dtype=float)
        rows.append({
            "group": name, "trades": int(len(part)),
            "average_result": float(part["net_pnl"].mean()) if len(part) else None,
            "average_r": float(part["r_multiple"].mean()) if len(part) else None,
            "average_holding_hours": float(holding.mean()) if len(part) else None,
            "share_long": float((part["direction"] == "long").mean()) if len(part) else None,
            **{f"exit_{reason}": float(exits.get(reason, 0.0))
               for reason in ("take_profit", "stop", "time_exit", "end_of_data")},
        })
    return pd.DataFrame(rows)
