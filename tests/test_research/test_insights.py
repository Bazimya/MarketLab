"""Scoreboard picks each strategy's latest validation (validation period, base costs); hand-checked sums."""

from __future__ import annotations

import pandas as pd
import pytest

from marketlab.research import catalog, insights
from tests.test_research.test_catalog import _row


def test_scoreboard_uses_the_latest_validation_headline_per_strategy() -> None:
    m = {"trades": 100, "win_rate": 0.55, "average_win": 60.0, "average_loss": -50.0, "total_spread_cost": 10.0,
         "total_slippage_cost": 2.0, "total_commission": 3.0, "total_swap": -1.0}
    records = [
        _row("old", "M5 validation summary", created="2026-12-01T00:00:00+00:00", verdict="FAIL"),
        _row("oldrun", "M5 validation, base costs (validation summary old)", created="2026-12-01T00:00:00+00:00",
             metrics={"trades": 1}),
        _row("new", "M5 validation summary", created="2026-12-20T00:00:00+00:00", verdict="PASS"),
        _row("newrun", "M5 validation, base costs (validation summary new)", created="2026-12-20T00:00:00+00:00",
             metrics=m),
        _row("dev", "M5 development (full) (validation summary new)", created="2026-12-20T00:00:00+00:00"),
        _row("bt", "Backtest", created="2026-12-23T00:00:00+00:00", metrics={"trades": 5}),
    ]
    [row] = insights.scoreboard(catalog.group_experiments(records))
    assert row.experiment.group_id == "new" and row.verdict == "PASS" and row.run["experiment_id"] == "newrun"
    assert row.breakeven_win_rate == pytest.approx(50 / 110)
    assert row.total_costs == pytest.approx(10 + 2 + 3 + 1)            # paying swap adds to costs
    assert insights.development_run(row.experiment)["experiment_id"] == "dev"


def test_winners_vs_losers_by_hand() -> None:
    trades = pd.DataFrame({
        "net_pnl": [30.0, 10.0, -20.0, 0.0], "r_multiple": [1.5, 0.5, -1.0, 0.0],
        "holding": pd.to_timedelta(["2h", "4h", "1h", "1h"]), "direction": ["long", "short", "long", "long"],
        "exit_reason": ["take_profit", "time_exit", "stop", "time_exit"]})
    wl = insights.winners_vs_losers(trades).set_index("group")
    win, loss = wl.loc["Winning trades"], wl.loc["Losing trades"]
    assert win["trades"] == 2 and win["average_result"] == 20.0 and win["average_r"] == 1.0
    assert win["average_holding_hours"] == 3.0 and win["share_long"] == 0.5
    assert win["exit_take_profit"] == 0.5 and win["exit_time_exit"] == 0.5
    assert loss["trades"] == 1 and loss["exit_stop"] == 1.0                # the break-even trade is in neither
