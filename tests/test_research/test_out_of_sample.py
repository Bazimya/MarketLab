"""The fixed out-of-sample check: runs the plan as written, records everything, and refuses anything else.

The strategy is a SYNTHETIC test fixture on a random walk, and the plan below is a TEST-ONLY plan on 2024
dates. Nothing here is a result about gold.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from marketlab.__main__ import main
from marketlab.config import load_config
from marketlab.research import catalog
from marketlab.research.out_of_sample import find_check, run_out_of_sample_check
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import (
    StrategyUnderTest,
    ValidationContext,
    ValidationNotReadyError,
    bootstrap_ci,
    check_criteria,
)
from tests.conftest import edit_yaml
from tests.test_research.test_validation import BARS, SeenTracker

DATASET = "synthetic-random-walk"
EVALUATE_START, EVALUATE_END, WARMUP_FROM = "2024-02-01", "2024-03-31", "2024-01-22"


class WindowTracker(SeenTracker):
    """Also records the earliest bar the strategy was given."""

    def __init__(self) -> None:
        super().__init__()
        self.earliest_bar_seen: list[pd.Timestamp] = []

    def __call__(self, bars, params):
        self.earliest_bar_seen.append(bars["time_utc"].min())
        return super().__call__(bars, params)


@pytest.fixture
def oos_config_dir(ready_config_dir: Path) -> Path:
    """Development starts after the evaluated days, as the real plan requires (TEST-ONLY dates)."""
    def research(d):
        d["periods"]["development"] = {"start": "2024-04-01", "end": "2024-07-31"}
        d["periods"]["validation"] = {"start": "2024-08-01", "end": "2024-09-30"}
        d["out_of_sample_checks"] = [{
            "name": "test plan", "status": "fixed", "fixed_on": "2026-12-24", "approved_by": "unit test",
            "dataset_id": DATASET, "evaluate": {"start": EVALUATE_START, "end": EVALUATE_END},
            "warmup_from": WARMUP_FROM, "strategies": ["SYNTHETIC-TEST v0.0.1", "SYNTHETIC-TEST v0.0.2", "SECOND-TEST v0.0.1"],
            "spread_multipliers": [1.0, 1.5, 2.0], "note": "test only"}]
    edit_yaml(ready_config_dir / "research.yaml", research)
    return ready_config_dir


def _ctx(tmp_path: Path, config_dir: Path, dataset_id: str = DATASET) -> ValidationContext:
    return ValidationContext(bars=BARS, timeframe="H1", dataset_id=dataset_id, dataset_hash="f" * 64,
                             config=load_config(config_dir), registry=ExperimentRegistry(tmp_path / "db.sqlite"),
                             report_dir=tmp_path / "reports")


def _strategy(tracker=None, name="SYNTHETIC-TEST", version="0.0.1", approved=True, experimental=False, warmup_bars=10):
    return StrategyUnderTest(name, version, tracker or WindowTracker(), {"k": 3.0}, warmup_bars=warmup_bars,
                             approved=approved, experimental=experimental)


def _plan(ctx: ValidationContext):
    return find_check(ctx.config.research.out_of_sample_checks)


def test_runs_the_plan_and_records_every_run(tmp_path: Path, oos_config_dir: Path) -> None:
    tracker = WindowTracker()
    ctx = _ctx(tmp_path, oos_config_dir)
    outcome = run_out_of_sample_check(_plan(ctx), _strategy(tracker), ctx)

    # One run per cost level in the plan, each recorded, plus the summary.
    assert [r["label"] for r in outcome.runs] == [
        "out-of-sample, base costs", "out-of-sample, spread x1.5", "out-of-sample, spread x2.0"]
    assert {r["window"] for r in outcome.runs} == {f"{EVALUATE_START}..{EVALUATE_END}"}
    assert len(ctx.registry.list_experiments()) == 4
    # The strategy never saw a bar after the evaluated days, nor one before the plan's warm-up date.
    assert max(tracker.latest_bar_seen) < pd.Timestamp("2024-04-01", tz="UTC")
    assert min(tracker.earliest_bar_seen) >= pd.Timestamp(WARMUP_FROM, tz="UTC")
    assert ctx.registry.list_holdout_events() == []
    # Higher costs cost more.
    costs = [r["metrics"]["total_spread_cost"] for r in outcome.runs]
    assert costs[0] > 0 and costs[0] < costs[1] < costs[2]

    summary = ctx.registry.get_experiment(outcome.summary_experiment_id)
    assert summary["status"] == "completed" and summary["verdict"] == outcome.verdict
    assert summary["validation_status"] == "Out-of-sample check (holdout untouched)"
    assert (str(summary["date_range_start"]), str(summary["date_range_end"])) == (EVALUATE_START, EVALUATE_END)
    assert [row["spread_multiplier"] for row in summary["metrics"]["cost_sensitivity"]] == [1.0, 1.5, 2.0]
    assert summary["metrics"]["checks"] == json.loads(json.dumps(outcome.checks, default=str))


def test_warm_up_never_reaches_before_the_plans_date(tmp_path: Path, oos_config_dir: Path) -> None:
    tracker = WindowTracker()
    ctx = _ctx(tmp_path, oos_config_dir)
    # 1000 hourly bars would reach back to early January; the plan allows bars from 22 Jan only.
    run_out_of_sample_check(_plan(ctx), _strategy(tracker, warmup_bars=1000), ctx)
    earliest = min(tracker.earliest_bar_seen)
    assert earliest == BARS.loc[BARS["time_utc"] >= pd.Timestamp(WARMUP_FROM, tz="UTC"), "time_utc"].iloc[0]


def test_verdict_is_the_fixed_criteria_applied_to_the_base_cost_run(tmp_path: Path, oos_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, oos_config_dir)
    outcome = run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    base = outcome.runs[0]
    assert base["scenario"] == "base costs"
    expected, checks, _ = check_criteria(base["metrics"], ctx.config.research.acceptance_criteria,
                                         bootstrap_ci(base["r_multiples"])[0], None, True, [])
    assert outcome.verdict == expected and outcome.checks == checks
    assert outcome.summary["headline"]["trades"] == base["metrics"]["trades"]


def test_report_and_catalog_name_it_an_out_of_sample_check(tmp_path: Path, oos_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, oos_config_dir)
    outcome = run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    assert outcome.text_report.name == f"out_of_sample_{outcome.summary_experiment_id}.txt"
    text = outcome.text_report.read_text()
    for part in ("OUT-OF-SAMPLE CHECK", "test plan", f"{EVALUATE_START}..{EVALUATE_END}", "NOT accessed", "WEAKNESSES"):
        assert part in text
    assert "Walk-forward" not in text  # neither the stability line nor its weakness: no folds are run here
    assert "One older period only" in text

    groups = catalog.group_experiments(ctx.registry.list_experiments())
    assert len(groups) == 1
    group = groups[0]
    assert group.kind == catalog.KIND_OUT_OF_SAMPLE and group.verdict == outcome.verdict
    assert len(group.members) == 3
    assert catalog.role(group.headline) == "Out-of-sample period, base costs"
    assert {catalog.role(m) for m in group.members} == {
        "Out-of-sample period, base costs", "Out-of-sample period, spread x1.5", "Out-of-sample period, spread x2.0"}


@pytest.mark.parametrize("kwargs, dataset_id, problem", [
    ({}, "another-dataset", "the plan names dataset synthetic-random-walk"),
    ({"name": "OTHER"}, DATASET, "is not one of the strategies the plan names"),
    ({"version": "0.0.3"}, DATASET, "is not one of the strategies the plan names"),
    ({"approved": False}, DATASET, "not an approved strategy version"),
    ({"experimental": True}, DATASET, "not an approved strategy version"),
])
def test_refuses_what_the_plan_does_not_name(tmp_path: Path, oos_config_dir: Path, kwargs, dataset_id, problem) -> None:
    tracker = WindowTracker()
    ctx = _ctx(tmp_path, oos_config_dir, dataset_id)
    with pytest.raises(ValidationNotReadyError, match=problem):
        run_out_of_sample_check(_plan(ctx), _strategy(tracker, **kwargs), ctx)
    assert ctx.registry.list_experiments() == [] and tracker.latest_bar_seen == []  # refused before running


def test_a_completed_check_is_never_re_run(tmp_path: Path, oos_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, oos_config_dir)
    first = run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    with pytest.raises(ValidationNotReadyError, match=f"already ran .*{first.summary_experiment_id}"):
        run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    assert len(ctx.registry.list_experiments()) == 4


def test_one_strategys_finished_check_does_not_block_another(tmp_path: Path, oos_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, oos_config_dir)
    run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    second = run_out_of_sample_check(_plan(ctx), _strategy(name="SECOND-TEST"), ctx)
    third = run_out_of_sample_check(_plan(ctx), _strategy(version="0.0.2"), ctx)   # another version of the first
    assert ctx.registry.get_experiment(second.summary_experiment_id)["strategy_name"] == "SECOND-TEST"
    assert ctx.registry.get_experiment(third.summary_experiment_id)["strategy_version"] == "0.0.2"
    assert len(ctx.registry.list_experiments()) == 12


def test_refuses_when_research_settings_are_incomplete(tmp_path: Path, oos_config_dir: Path) -> None:
    edit_yaml(oos_config_dir / "sessions.yaml", lambda d: d.update({"broker_server_timezone": None}))
    ctx = _ctx(tmp_path, oos_config_dir)
    with pytest.raises(ValidationNotReadyError):
        run_out_of_sample_check(_plan(ctx), _strategy(), ctx)
    assert ctx.registry.list_experiments() == []


def test_find_check_by_name(oos_config_dir: Path) -> None:
    checks = load_config(oos_config_dir).research.out_of_sample_checks
    assert find_check(checks).name == "test plan"
    assert find_check(checks, "test plan").name == "test plan"
    with pytest.raises(ValueError, match="no out-of-sample check named"):
        find_check(checks, "missing")
    with pytest.raises(ValueError, match="0 out-of-sample checks"):
        find_check([])


def test_command_refuses_a_dataset_that_is_not_there(tmp_path: Path, config_dir: Path) -> None:
    args = ["--config-dir", str(config_dir), "--db-path", str(tmp_path / "db.sqlite"),
            "--log-dir", str(tmp_path / "logs"), "--data-root", str(tmp_path / "data")]
    assert main(args + ["oos-check", "no-such-dataset", "--strategy", "MLH-1"]) == 1
    assert not (tmp_path / "db.sqlite").exists() or ExperimentRegistry(tmp_path / "db.sqlite").list_experiments() == []
