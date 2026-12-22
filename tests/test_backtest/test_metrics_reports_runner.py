"""Metrics (hand-calculated), reports, and the experiment runner."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from marketlab.backtest.engine import BacktestSettings
from marketlab.backtest.metrics import compute_metrics
from marketlab.backtest.runner import DatasetQualityError, load_processed_dataset, run_experiment
from marketlab.config import Period, ResearchPeriods
from marketlab.instruments.costs import CostScenario
from marketlab.research.holdout import HoldoutAccessError
from marketlab.research.registry import ExperimentRegistry
from tests.test_backtest.fictional import models
from tests.test_backtest.test_engine import BARS, LONG, SETTINGS, SHORT


def _trades(nets: list[float]) -> pd.DataFrame:
    """Synthetic closed trades with given net results; costs set to simple round numbers."""
    rows, balance = [], 1000.0
    for i, net in enumerate(nets):
        balance += net
        rows.append(
            {
                "direction": "long" if i % 2 == 0 else "short",
                "entry_time": pd.Timestamp("2024-01-15 10:00", tz="UTC") + pd.Timedelta(days=i),
                "exit_time": pd.Timestamp("2024-01-15 12:00", tz="UTC") + pd.Timedelta(days=i),
                "holding": pd.Timedelta(hours=2),
                "net_pnl": net, "gross_pnl": net + 2.0, "spread_cost": 1.0, "slippage_cost": 0.5,
                "commission": 0.5, "swap": 0.0, "r_multiple": net / 10.0, "planned_rr": 2.0,
                "ambiguous": i == 1, "gap_fill": False, "exit_reason": "stop" if net < 0 else "take_profit",
                "balance_after": balance,
            }
        )
    return pd.DataFrame(rows)


def test_metrics_by_hand() -> None:
    # nets: +20, -10, -10, +30, -5   balance path: 1000, 1020, 1010, 1000, 1030, 1025
    m = compute_metrics(_trades([20, -10, -10, 30, -5]), 1000.0, None, None)
    assert m["trades"] == 5 and m["winning_trades"] == 2 and m["losing_trades"] == 3
    assert m["win_rate"] == pytest.approx(0.4)
    assert m["gross_profit"] == 50 and m["gross_loss"] == -25
    assert m["profit_factor"] == pytest.approx(2.0)
    assert m["net_profit"] == 25 and m["expectancy"] == pytest.approx(5.0)
    assert m["expectancy_r"] == pytest.approx(0.5)
    assert m["average_win"] == 25 and m["average_loss"] == pytest.approx(-25 / 3)
    assert m["max_drawdown"] == pytest.approx(20.0)            # peak 1020 -> trough 1000
    assert m["max_drawdown_percent"] == pytest.approx(20 / 1020 * 100)
    assert (m["max_consecutive_wins"], m["max_consecutive_losses"]) == (1, 2)
    assert m["net_profit_before_costs"] == pytest.approx(35.0)  # 25 + 5 trades * 2.00 costs
    assert m["total_spread_cost"] == 5.0
    assert m["ambiguous_trades"] == 1 and m["ambiguous_percent"] == pytest.approx(20.0)
    assert m["ending_balance"] == 1025 and m["return_percent"] == pytest.approx(2.5)
    assert {r["group"]: r["trades"] for r in m["by_direction"]} == {"long": 3, "short": 2}


def test_no_trades_gives_empty_metrics() -> None:
    assert compute_metrics(pd.DataFrame(), 1000.0, None, None) == {"trades": 0, "ending_balance": 1000.0, "return_percent": 0.0}


# --- runner -----------------------------------------------------------------------------

PERIODS = ResearchPeriods(
    development=Period(start=date(2024, 1, 1), end=date(2024, 6, 30)),
    validation=Period(start=date(2024, 7, 1), end=date(2024, 9, 30)),
    holdout=Period(start=date(2024, 10, 1), end=date(2024, 12, 31)),
)


def _experiment(tmp_path: Path, bars=BARS, periods=PERIODS, scenario=CostScenario(), proposals=(LONG, SHORT)):
    instrument, costs = models(scenario)
    registry = ExperimentRegistry(tmp_path / "db.sqlite")
    outcome = run_experiment(
        bars=bars, proposals=list(proposals), strategy_name="TEST-ONLY", strategy_version="0.0.0",
        dataset_id="synthetic", dataset_hash="0" * 64, config_hash="c" * 64, instrument=instrument,
        costs=costs, settings=SETTINGS, periods=periods, registry=registry, report_dir=tmp_path / "reports",
    )
    return outcome, registry


def test_experiment_is_recorded_with_metrics(tmp_path: Path) -> None:
    outcome, registry = _experiment(tmp_path)
    record = registry.get_experiment(outcome.experiment_id)
    assert record["status"] == "completed" and record["trade_count"] == 2
    assert record["metrics"]["net_profit"] == pytest.approx(105.08 - 122.22)
    assert record["cost_assumptions"]["spread"]["source_category"] == "user_assumption"
    assert record["verdict"] is None  # a single backtest gives no PASS/FAIL verdict


def test_reports_contain_required_sections(tmp_path: Path) -> None:
    outcome, _ = _experiment(tmp_path)
    text = outcome.text_report.read_text()
    for section in ("Strategy:", "Dataset:", "Sample size:", "ASSUMPTIONS", "LIMITATIONS", "net_profit", "ambiguous_trades"):
        assert section in text
    assert "No minimum sample size is fixed" in text
    html = outcome.html_report.read_text()
    assert "<svg" in html and "Assumptions" in html


def test_zero_cost_report_is_labelled_comparison_only(tmp_path: Path) -> None:
    outcome, _ = _experiment(tmp_path, scenario=CostScenario("zero", zero_cost=True))
    assert "ZERO-COST COMPARISON ONLY" in outcome.text_report.read_text()


def test_holdout_dates_are_refused_and_nothing_is_recorded(tmp_path: Path) -> None:
    holdout_now = ResearchPeriods(holdout=Period(start=date(2024, 1, 15), end=date(2024, 1, 31)))
    with pytest.raises(HoldoutAccessError):
        _experiment(tmp_path, periods=holdout_now)
    assert ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() == []


def test_failed_run_is_recorded_as_failed(tmp_path: Path) -> None:
    bad = BARS.copy()
    bad.loc[2, "high"] = 90.0
    with pytest.raises(Exception):
        _experiment(tmp_path, bars=bad)
    (record,) = ExperimentRegistry(tmp_path / "db.sqlite").list_experiments()
    assert record["status"] == "failed" and "FAILED" in record["notes"]


# --- loading M2 processed datasets ----------------------------------------------------------


def _processed_csv(path: Path, flags: list[str]) -> Path:
    rows = []
    for i, flag in enumerate(flags):
        rows.append({"source_line": i + 2, "time_server": "", "time_utc": f"2024-01-15T10:0{i}:00Z",
                     "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "tick_volume": 1, "volume": "",
                     "spread": 20, "flags": flag})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_dataset_with_error_rows_is_refused_unless_excluded(tmp_path: Path) -> None:
    path = _processed_csv(tmp_path / "d.csv", ["", "invalid_ohlc;", "outlier_return;", ""])
    with pytest.raises(DatasetQualityError, match="1 rows have error flags"):
        load_processed_dataset(path)
    bars, info = load_processed_dataset(path, exclude_error_rows=True)
    assert len(bars) == 3 and info["excluded_error_rows"] == 1  # warning rows are kept
    assert str(bars["time_utc"].dt.tz) == "UTC"
