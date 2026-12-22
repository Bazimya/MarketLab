"""Tests for the experiment registry: records are kept, finished ones are frozen, nothing is deleted."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from marketlab.research.registry import ExperimentRegistry, RegistryError, git_state


@pytest.fixture
def registry(tmp_path: Path) -> ExperimentRegistry:
    return ExperimentRegistry(tmp_path / "db" / "test.sqlite")


def _start(registry: ExperimentRegistry, **overrides) -> str:
    values = dict(
        strategy_name="TEST-STRATEGY",
        strategy_version="0.0.1",
        dataset_id="test-dataset",
        dataset_hash="abc123",
        config_hash="def456",
        date_range_start=date(2020, 1, 1),
        date_range_end=date(2020, 12, 31),
        timeframes=["H1", "M15"],
        cost_assumptions={"spread": "user_assumption", "spread_multiplier": 1.0},
    )
    values.update(overrides)
    return registry.start_experiment(**values)


def test_database_file_and_tables_are_created(tmp_path: Path) -> None:
    db = tmp_path / "db" / "new.sqlite"
    ExperimentRegistry(db)
    tables = {row[0] for row in sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"experiments", "criteria_changes", "holdout_events", "schema_info"} <= tables


def test_opening_an_existing_database_keeps_its_data(tmp_path: Path) -> None:
    db = tmp_path / "db" / "x.sqlite"
    experiment_id = _start(ExperimentRegistry(db))
    assert ExperimentRegistry(db).get_experiment(experiment_id)["strategy_name"] == "TEST-STRATEGY"


def test_started_experiment_records_all_fields(registry: ExperimentRegistry) -> None:
    record = registry.get_experiment(_start(registry))
    assert record["status"] == "running"
    assert record["timeframes"] == ["H1", "M15"]
    assert record["cost_assumptions"] == {"spread": "user_assumption", "spread_multiplier": 1.0}
    assert record["date_range_start"] == "2020-01-01"
    assert record["dataset_hash"] == "abc123" and record["config_hash"] == "def456"
    assert record["verdict"] is None


def test_finish_records_results(registry: ExperimentRegistry) -> None:
    experiment_id = _start(registry)
    registry.finish_experiment(
        experiment_id, status="completed", trade_count=42, metrics={"profit_factor": 0.9}, verdict="FAIL"
    )
    record = registry.get_experiment(experiment_id)
    assert (record["status"], record["trade_count"], record["verdict"]) == ("completed", 42, "FAIL")
    assert record["metrics"] == {"profit_factor": 0.9}


def test_finished_experiment_cannot_be_changed(registry: ExperimentRegistry) -> None:
    experiment_id = _start(registry)
    registry.finish_experiment(experiment_id, status="completed", verdict="FAIL")
    with pytest.raises(RegistryError, match="cannot be changed"):
        registry.finish_experiment(experiment_id, status="completed", verdict="PASS")
    assert registry.get_experiment(experiment_id)["verdict"] == "FAIL"


def test_finished_experiment_cannot_be_changed_even_with_raw_sql(registry: ExperimentRegistry) -> None:
    experiment_id = _start(registry)
    registry.finish_experiment(experiment_id, status="failed")
    conn = sqlite3.connect(registry.db_path)
    with pytest.raises(sqlite3.DatabaseError, match="cannot be changed"):
        conn.execute("UPDATE experiments SET verdict = 'PASS' WHERE experiment_id = ?", (experiment_id,))


@pytest.mark.parametrize("table", ["experiments", "criteria_changes", "holdout_events"])
def test_rows_can_never_be_deleted(registry: ExperimentRegistry, table: str) -> None:
    experiment_id = _start(registry)
    registry.record_criteria_change({"min_trades": 100}, {"min_trades": 150}, "test reason", experiment_id)
    registry.record_holdout_event("accessed", date(2024, 1, 1), date(2024, 12, 31), "test")
    conn = sqlite3.connect(registry.db_path)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute(f"DELETE FROM {table}")
    assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1


def test_failed_and_abandoned_experiments_stay_listed(registry: ExperimentRegistry) -> None:
    a, b, c = _start(registry), _start(registry), _start(registry)
    registry.finish_experiment(a, status="failed", notes="crashed")
    registry.finish_experiment(b, status="abandoned")
    registry.finish_experiment(c, status="completed", verdict="INCONCLUSIVE")
    assert [r["status"] for r in registry.list_experiments()] == ["failed", "abandoned", "completed"]


def test_invalid_status_and_verdict_are_rejected(registry: ExperimentRegistry) -> None:
    experiment_id = _start(registry)
    with pytest.raises(RegistryError):
        registry.finish_experiment(experiment_id, status="great")
    with pytest.raises(RegistryError):
        registry.finish_experiment(experiment_id, status="completed", verdict="PROFITABLE")


def test_unknown_experiment_id_is_an_error(registry: ExperimentRegistry) -> None:
    with pytest.raises(RegistryError, match="no experiment"):
        registry.get_experiment("does-not-exist")


def test_reversed_date_range_is_rejected(registry: ExperimentRegistry) -> None:
    with pytest.raises(RegistryError):
        _start(registry, date_range_start=date(2021, 1, 1), date_range_end=date(2020, 1, 1))


def test_criteria_change_is_recorded_and_frozen(registry: ExperimentRegistry) -> None:
    registry.record_criteria_change({"min_trades": 100}, {"min_trades": 150}, "owner decision 2026-12-22")
    change = registry.list_criteria_changes()[0]
    assert change["previous_criteria"] == {"min_trades": 100} and change["new_criteria"] == {"min_trades": 150}
    conn = sqlite3.connect(registry.db_path)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE criteria_changes SET reason = 'changed my mind'")


def test_criteria_change_needs_a_reason(registry: ExperimentRegistry) -> None:
    with pytest.raises(RegistryError):
        registry.record_criteria_change({}, {}, "   ")


def test_git_state_outside_a_repository_is_none(tmp_path: Path) -> None:
    assert git_state(tmp_path) == (None, None)
