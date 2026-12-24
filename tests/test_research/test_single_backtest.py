"""Single backtest: user capital, risk and harsher costs are recorded; the holdout and lighter costs are refused."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from marketlab.config import load_config
from marketlab.research.datasets import ResearchDatasetError
from marketlab.research.jobs import BacktestRequest, check_backtest_request, run_single_backtest
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import ValidationNotReadyError
from tests.test_research.test_validate_command import _base_args, _import_and_process, _write_mt5_export


@pytest.fixture
def dataset(tmp_path: Path, ready_config_dir: Path) -> str:
    _write_mt5_export(tmp_path / "XAUUSD_M15.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    return _import_and_process(tmp_path, _base_args(tmp_path, ready_config_dir), "XAUUSD_M15.csv", "M15")


def _request(dataset_id: str, **changes) -> BacktestRequest:
    values = dict(strategy_name="MLH-3", dataset_id=dataset_id, start=date(2024, 3, 1), end=date(2024, 8, 31),
                  starting_balance=25000.0, risk_percent=0.5, name="half risk")
    values.update(changes)
    return BacktestRequest(**values)


def _run(tmp_path: Path, config_dir: Path, request: BacktestRequest):
    return run_single_backtest(request, config=load_config(config_dir), data_root=tmp_path / "data",
                               db_path=tmp_path / "db.sqlite", report_dir=tmp_path / "reports")


def test_recorded_with_the_chosen_settings(tmp_path: Path, ready_config_dir: Path, dataset: str) -> None:
    job = _run(tmp_path, ready_config_dir, _request(dataset, spread_multiplier=2.0, slippage_points=8.0))
    record = ExperimentRegistry(tmp_path / "db.sqlite").get_experiment(job.outcome.experiment_id)
    assert record["status"] == "completed" and record["verdict"] is None and record["notes"] == 'Backtest "half risk"'
    settings = record["metrics"]["data_info"]["backtest_settings"]
    assert settings["starting_balance"] == 25000.0 and settings["risk_per_trade_percent"] == 0.5
    assert record["metrics"]["data_info"]["evaluated_window"] == "2024-03-01..2024-08-31"
    costs = record["cost_assumptions"]
    assert costs["spread"]["multiplier"] == 2.0
    assert costs["slippage"] == {"points_per_market_fill": 8.0, "source_category": "stress_test"}
    trades = job.outcome.result.trades
    if not trades.empty:   # every trade is inside the chosen window, sized from the chosen capital
        assert trades["entry_time"].min() >= __import__("pandas").Timestamp("2024-03-01", tz="UTC")
        assert trades["signal_time"].max() < __import__("pandas").Timestamp("2024-09-01", tz="UTC")
        assert trades["balance_before"].iloc[0] == 25000.0


@pytest.mark.parametrize("changes, message", [
    ({"start": date(2024, 9, 1), "end": date(2024, 10, 15)}, "overlap the final holdout"),
    ({"spread_multiplier": 0.5}, "never lighter"),
    ({"slippage_points": 1.0}, "below the configured 5"),
    ({"risk_percent": 0.0}, "risk per trade"),
    ({"risk_percent": 25.0}, "risk per trade"),
    ({"starting_balance": 0.0}, "starting capital"),
    ({"start": date(2024, 5, 1), "end": date(2024, 4, 1)}, "start date is after"),
    ({"strategy_name": "EDGE-2.1"}, "not an approved strategy"),
])
def test_refused_before_anything_runs(tmp_path: Path, ready_config_dir: Path, dataset: str, changes, message) -> None:
    request = _request(dataset, **changes)
    assert any(message in p for p in check_backtest_request(request, load_config(ready_config_dir)))
    with pytest.raises(ValidationNotReadyError, match=message):
        _run(tmp_path, ready_config_dir, request)
    assert ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() == []      # nothing recorded


def test_dates_outside_the_data_are_refused(tmp_path: Path, ready_config_dir: Path, dataset: str) -> None:
    with pytest.raises(ResearchDatasetError, match="dataset covers"):
        _run(tmp_path, ready_config_dir, _request(dataset, start=date(2023, 6, 1), end=date(2024, 2, 1)))


def test_warmup_never_reaches_into_the_holdout(tmp_path: Path, ready_config_dir: Path, dataset: str) -> None:
    """Whatever the request, no bar after the chosen end is ever handed to the backtest."""
    job = _run(tmp_path, ready_config_dir, _request(dataset, start=date(2024, 9, 1), end=date(2024, 9, 30)))
    assert job.outcome.result.bars_last < __import__("pandas").Timestamp("2024-10-01", tz="UTC")


def test_no_trade_comes_from_the_warm_up_bars(tmp_path: Path, ready_config_dir: Path, dataset: str) -> None:
    """MLH-2 signals every weekday and needs weeks of warm-up: none of those warm-up signals may trade."""
    import pandas as pd

    job = _run(tmp_path, ready_config_dir, _request(dataset, strategy_name="MLH-2", start=date(2024, 4, 1),
                                                    end=date(2024, 4, 30)))
    trades = job.outcome.result.trades
    assert job.outcome.result.bars_first < pd.Timestamp("2024-03-15", tz="UTC")      # warm-up bars were given
    assert len(trades) >= 15                                                          # about one a weekday
    assert trades["signal_time"].min() >= pd.Timestamp("2024-04-01", tz="UTC")
    assert trades["signal_time"].max() < pd.Timestamp("2024-05-01", tz="UTC")
