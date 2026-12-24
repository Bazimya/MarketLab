"""Performance metrics, each with a plain-English explanation (CLAUDE.md §12).

"Net" always means after spread, slippage, commission and swap. "Before costs" means the
bid-to-bid price move only. The net figures are the headline. Before-cost figures are
shown only to make the cost contribution visible.

Drawdown is measured on the closed-trade balance (after each exit). Losses while a trade
is still open are not included, so the true intratrade drawdown can be larger. This is
stated in every report.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from marketlab.analysis.sessions import session_names
from marketlab.config import SessionsConfig

DESCRIPTIONS: dict[str, str] = {
    "trades": "Number of completed simulated trades.",
    "winning_trades": "Trades whose net result (after all costs) was above zero.",
    "losing_trades": "Trades whose net result was below zero.",
    "breakeven_trades": "Trades whose net result was exactly zero.",
    "win_rate": "Winning trades divided by all trades.",
    "gross_profit": "Sum of net results of the winning trades (after costs).",
    "gross_loss": "Sum of net results of the losing trades (after costs, a negative number).",
    "net_profit": "Total result after all costs. This is the headline figure.",
    "net_profit_before_costs": "Total result from price movement alone, before any cost. Comparison only.",
    "profit_factor": "Gross profit divided by the absolute gross loss. Above 1 means winners outweighed losers.",
    "expectancy": "Average net result per trade, in account currency.",
    "expectancy_r": "Average net result per trade, in units of the planned risk (R). 0.1 means 10% of the risk.",
    "average_win": "Average net result of winning trades.",
    "average_loss": "Average net result of losing trades.",
    "max_drawdown": "Largest fall of the closed-trade balance from a previous peak, in money.",
    "max_drawdown_percent": "That largest fall as a percentage of the peak it fell from.",
    "average_planned_rr": "Average planned reward-to-risk ratio (target distance / stop distance) of trades with a target.",
    "average_holding_hours": "Average time from entry to exit, in hours.",
    "max_consecutive_wins": "Longest run of winning trades in a row.",
    "max_consecutive_losses": "Longest run of losing trades in a row.",
    "total_spread_cost": "Money lost to the bid/ask spread.",
    "total_slippage_cost": "Money lost to assumed slippage.",
    "total_commission": "Money paid in commission.",
    "total_swap": "Net overnight financing (negative = paid).",
    "cost_share_of_gross_move": "Total costs as a share of the absolute before-cost result. Shows how much costs matter.",
    "ambiguous_trades": "Trades where stop and target were both touched inside one bar. Counted as stopped out (conservative).",
    "ambiguous_percent": "Ambiguous trades as a percentage of all trades.",
    "gap_fills": "Exits filled at a gapped open price instead of the stop or target level.",
    "end_of_data_exits": "Trades still open when the data ended, closed at the last price.",
    "time_exits": "Trades closed by the strategy's time exit (neither stop nor target reached in time).",
    "exposure_percent": "Share of the tested time span during which a position was open.",
    "ending_balance": "Account balance after the last trade.",
    "return_percent": "Net profit as a percentage of the starting balance.",
}


def _max_streak(signs: list[int], wanted: int) -> int:
    best = run = 0
    for s in signs:
        run = run + 1 if s == wanted else 0
        best = max(best, run)
    return best


def _group(trades: pd.DataFrame, key: pd.Series) -> list[dict[str, Any]]:
    out = []
    for name, group in trades.groupby(key, sort=True):
        out.append({"group": str(name), "trades": int(len(group)), "net_profit": float(group["net_pnl"].sum()),
                    "win_rate": float((group["net_pnl"] > 0).mean())})
    return out


def compute_metrics(
    trades: pd.DataFrame,
    starting_balance: float,
    span_start: Optional[pd.Timestamp],
    span_end: Optional[pd.Timestamp],
    sessions: Optional[SessionsConfig] = None,
) -> dict[str, Any]:
    n = len(trades)
    m: dict[str, Any] = {"trades": n}
    if n == 0:
        m.update({"ending_balance": starting_balance, "return_percent": 0.0})
        return m

    net = trades["net_pnl"]
    wins, losses = net[net > 0], net[net < 0]
    gross_profit, gross_loss = float(wins.sum()), float(losses.sum())
    costs_total = float(trades["spread_cost"].sum() + trades["slippage_cost"].sum() + trades["commission"].sum()
                        - trades["swap"].sum())
    gross_move = float(trades["gross_pnl"].sum())

    balances = np.concatenate([[starting_balance], trades["balance_after"].to_numpy(float)])
    peaks = np.maximum.accumulate(balances)
    drawdowns = peaks - balances
    worst = int(np.argmax(drawdowns))

    signs = [1 if x > 0 else (-1 if x < 0 else 0) for x in net]
    holding_hours = trades["holding"].dt.total_seconds() / 3600
    with_target = trades["planned_rr"].dropna()

    m.update(
        {
            "winning_trades": int(len(wins)),
            "losing_trades": int(len(losses)),
            "breakeven_trades": int((net == 0).sum()),
            "win_rate": len(wins) / n,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "net_profit": float(net.sum()),
            "net_profit_before_costs": gross_move,
            "profit_factor": (gross_profit / abs(gross_loss)) if gross_loss < 0 else None,
            "expectancy": float(net.mean()),
            "expectancy_r": float(trades["r_multiple"].mean()),
            "average_win": float(wins.mean()) if len(wins) else None,
            "average_loss": float(losses.mean()) if len(losses) else None,
            "max_drawdown": float(drawdowns[worst]),
            "max_drawdown_percent": float(drawdowns[worst] / peaks[worst] * 100) if peaks[worst] > 0 else None,
            "average_planned_rr": float(with_target.mean()) if len(with_target) else None,
            "average_holding_hours": float(holding_hours.mean()),
            "max_consecutive_wins": _max_streak(signs, 1),
            "max_consecutive_losses": _max_streak(signs, -1),
            "total_spread_cost": float(trades["spread_cost"].sum()),
            "total_slippage_cost": float(trades["slippage_cost"].sum()),
            "total_commission": float(trades["commission"].sum()),
            "total_swap": float(trades["swap"].sum()),
            "cost_share_of_gross_move": (costs_total / abs(gross_move)) if gross_move else None,
            "ambiguous_trades": int(trades["ambiguous"].sum()),
            "ambiguous_percent": float(trades["ambiguous"].mean() * 100),
            "gap_fills": int(trades["gap_fill"].sum()),
            "end_of_data_exits": int((trades["exit_reason"] == "end_of_data").sum()),
            "time_exits": int((trades["exit_reason"] == "time_exit").sum()),
            "ending_balance": float(balances[-1]),
            "return_percent": float((balances[-1] - starting_balance) / starting_balance * 100),
        }
    )
    if span_start is not None and span_end is not None and span_end > span_start:
        m["exposure_percent"] = float(trades["holding"].sum() / (span_end - span_start) * 100)

    exit_utc = trades["exit_time"].dt.tz_convert("UTC").dt.tz_localize(None)
    m["by_direction"] = _group(trades, trades["direction"])
    m["by_month"] = _group(trades, exit_utc.dt.to_period("M"))
    m["by_year"] = _group(trades, exit_utc.dt.year)
    if sessions is not None and sessions.sessions:
        labels = trades["entry_time"].map(lambda t: "+".join(session_names(t, sessions)) or "outside sessions")
        m["by_session"] = _group(trades, labels)
    else:
        m["by_session"] = "no sessions configured in config/sessions.yaml"
    return m


def equity_and_drawdown(trades: pd.DataFrame, starting_balance: float) -> pd.DataFrame:
    """Closed-trade balance and drawdown after each trade, for charts.

    One row for the start (at the first entry time) and one per closed trade (at its exit time):
    balance, running peak, drawdown in money (peak - balance, never negative) and in percent of the peak, and the return
    since the start in percent of the starting balance.
    Same definition as max_drawdown in compute_metrics, so the chart and the headline number agree.
    """
    columns = ["time", "balance", "peak", "drawdown", "drawdown_percent", "return_percent"]
    if trades.empty:
        return pd.DataFrame(columns=columns)
    times = [trades["entry_time"].iloc[0]] + list(trades["exit_time"])
    balances = np.concatenate([[float(starting_balance)], trades["balance_after"].to_numpy(float)])
    peaks = np.maximum.accumulate(balances)
    drawdown = peaks - balances
    percent = np.where(peaks > 0, drawdown / np.where(peaks > 0, peaks, 1) * 100, np.nan)
    returns = (balances - float(starting_balance)) / float(starting_balance) * 100
    return pd.DataFrame({"time": times, "balance": balances, "peak": peaks, "drawdown": drawdown,
                         "drawdown_percent": percent, "return_percent": returns})[columns]
