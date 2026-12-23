"""M5 validation: walk-forward windows, bootstrap, verdict logic, holdout safety, end-to-end runs.

The strategy here is a SYNTHETIC test fixture, not a trading idea, and the price data is a
random walk. Results from these tests say nothing about any real strategy.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketlab.config import AcceptanceCriteria, Period, load_config
from marketlab.research.holdout import FINAL_HOLDOUT_CONFIRMATION, HoldoutAccessError, mark_holdout_contaminated
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import (
    StrategyUnderTest,
    ValidationContext,
    ValidationNotReadyError,
    bootstrap_ci,
    check_criteria,
    readiness_problems,
    run_final_holdout_evaluation,
    run_validation,
    slice_for_window,
    walk_forward_windows,
)
from marketlab.signals import TradeProposal

HOLDOUT_START = pd.Timestamp("2024-10-01", tz="UTC")


# --- fixtures ----------------------------------------------------------------------------


def _synthetic_bars() -> pd.DataFrame:
    rng = np.random.default_rng(7)
    times = pd.date_range("2024-01-01", "2024-12-31 23:00", freq="h", tz="UTC")
    times = times[times.day_of_week < 5]
    close = 2000 + np.cumsum(rng.normal(0, 1.5, len(times)))
    open_ = np.concatenate([[2000.0], close[:-1]])
    high = np.maximum(open_, close) + np.abs(rng.normal(0, 0.8, len(times)))
    low = np.minimum(open_, close) - np.abs(rng.normal(0, 0.8, len(times)))
    return pd.DataFrame({"time_utc": times, "open": open_, "high": high, "low": low, "close": close, "spread": np.nan})


BARS = _synthetic_bars()


class SeenTracker:
    """Synthetic test strategy: at 10:00 UTC, follow the last 5-bar move; stop k, target 2k."""

    def __init__(self, extra_early_proposal: bool = False) -> None:
        self.latest_bar_seen: list[pd.Timestamp] = []
        self.extra_early_proposal = extra_early_proposal

    def __call__(self, bars: pd.DataFrame, params) -> list[TradeProposal]:
        self.latest_bar_seen.append(bars["time_utc"].max())
        k = params["k"]
        out = []
        for i in range(5, len(bars)):
            t = bars["time_utc"].iloc[i]
            if t.hour != 10:
                continue
            c = bars["close"].iloc[i]
            if c > bars["close"].iloc[i - 5]:
                out.append(TradeProposal(t, "long", stop_price=c - k, take_profit_price=c + 2 * k))
            else:
                out.append(TradeProposal(t, "short", stop_price=c + k + 0.5, take_profit_price=c - 2 * k))
        if self.extra_early_proposal:
            t, c = bars["time_utc"].iloc[0], bars["close"].iloc[0]
            out.append(TradeProposal(t, "long", stop_price=c - k))
        return out


def _ctx(tmp_path: Path, config_dir: Path) -> ValidationContext:
    return ValidationContext(bars=BARS, timeframe="H1", dataset_id="synthetic-random-walk", dataset_hash="f" * 64,
                             config=load_config(config_dir), registry=ExperimentRegistry(tmp_path / "db.sqlite"),
                             report_dir=tmp_path / "reports")


def _strategy(tracker=None, approved=True) -> StrategyUnderTest:
    return StrategyUnderTest("SYNTHETIC-TEST", "0.0.1", tracker or SeenTracker(), {"k": 3.0}, warmup_bars=10, approved=approved)


# --- building blocks ---------------------------------------------------------------------


def test_walk_forward_windows_by_hand() -> None:
    # 2024-01-01..2024-06-30 = 182 days -> 61, 61, 60 (2024 is a leap year)
    windows = walk_forward_windows(Period(start=date(2024, 1, 1), end=date(2024, 6, 30)), 3)
    assert [(w.start, w.end) for w in windows] == [
        (date(2024, 1, 1), date(2024, 3, 1)),
        (date(2024, 3, 2), date(2024, 5, 1)),
        (date(2024, 5, 2), date(2024, 6, 30)),
    ]


def test_slice_never_includes_bars_after_the_window() -> None:
    window = Period(start=date(2024, 7, 1), end=date(2024, 9, 30))
    sliced, start, end_exclusive = slice_for_window(BARS, window, warmup_bars=10)
    assert sliced["time_utc"].max() < end_exclusive == pd.Timestamp("2024-10-01", tz="UTC")
    assert (sliced["time_utc"] < start).sum() == 10  # exactly the warm-up bars


def test_bootstrap_is_deterministic_and_sensible() -> None:
    values = [1.0, -1.0, 2.0, -1.0, 0.5, -1.0, 2.0]
    first, second = bootstrap_ci(values), bootstrap_ci(values)
    assert first == second
    assert first[0] < np.mean(values) < first[1]
    # Pinned result for the fixed seed: anyone re-running gets exactly this interval.
    # (40 continuous values, so an unseeded generator would almost surely differ.)
    continuous = np.round(np.random.default_rng(1).normal(0.1, 1.2, 40), 4).tolist()
    assert bootstrap_ci(continuous) == (pytest.approx(-0.24799275), pytest.approx(0.447977125))
    assert bootstrap_ci([0.3, 0.3, 0.3]) == (pytest.approx(0.3), pytest.approx(0.3))
    assert bootstrap_ci([1.0]) == (None, None)


CRITERIA = AcceptanceCriteria(status="fixed", fixed_on=date(2026, 12, 22), min_trades=30, min_profit_factor=1.2,
                              min_expectancy_r=0.1, max_drawdown_percent=20.0)
GOOD = {"trades": 50, "losing_trades": 20, "profit_factor": 1.5, "expectancy_r": 0.2, "max_drawdown_percent": 10.0}


@pytest.mark.parametrize(
    "metrics, approved, failed, verdict",
    [
        (GOOD, True, [], "PASS"),
        ({**GOOD, "profit_factor": 1.1}, True, [], "FAIL"),
        ({**GOOD, "max_drawdown_percent": 30.0}, True, [], "FAIL"),
        ({**GOOD, "trades": 12}, True, [], "INCONCLUSIVE"),
        (GOOD, False, [], "INVALID"),
        (GOOD, True, ["validation: no bars"], "INVALID"),
    ],
)
def test_verdict_rules(metrics, approved, failed, verdict) -> None:
    assert check_criteria(metrics, CRITERIA, None, None, approved, failed)[0] == verdict


def test_optional_criteria_ci_and_stress() -> None:
    strict = CRITERIA.model_copy(update={"min_ci_lower_expectancy_r": 0.0, "must_pass_at_spread_multiplier": 1.5})
    assert check_criteria(GOOD, strict, 0.05, {"profit_factor": 1.3, "expectancy_r": 0.15}, True, [])[0] == "PASS"
    assert check_criteria(GOOD, strict, -0.01, {"profit_factor": 1.3, "expectancy_r": 0.15}, True, [])[0] == "FAIL"
    assert check_criteria(GOOD, strict, 0.05, {"profit_factor": 1.0, "expectancy_r": 0.15}, True, [])[0] == "FAIL"


# --- readiness ------------------------------------------------------------------------------


def test_real_project_is_ready() -> None:
    assert readiness_problems(load_config()) == []   # every input set 2026-12-23 (docs/DECISIONS.md)


def test_unready_config_says_why(unready_config_dir: Path) -> None:
    problems = readiness_problems(load_config(unready_config_dir))
    assert any("holdout" in p for p in problems)
    assert any("broker server timezone" in p for p in problems)


def test_complete_config_is_ready(ready_config_dir: Path) -> None:
    assert readiness_problems(load_config(ready_config_dir)) == []


def test_validation_refuses_to_start_when_not_ready(tmp_path: Path, unready_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, unready_config_dir)
    with pytest.raises(ValidationNotReadyError, match="holdout"):
        run_validation(_strategy(), ctx)
    assert ctx.registry.list_experiments() == []


# --- end to end ------------------------------------------------------------------------------


def test_full_validation_records_everything_and_never_touches_the_holdout(tmp_path: Path, ready_config_dir: Path) -> None:
    tracker = SeenTracker()
    ctx = _ctx(tmp_path, ready_config_dir)
    outcome = run_validation(_strategy(tracker), ctx, folds=4, param_grid={"k": [2.5, 3.5]})

    assert outcome.verdict in {"PASS", "FAIL", "INCONCLUSIVE"}  # approved + all runs OK -> never INVALID
    # The strategy never received a single holdout bar, and the holdout was never opened.
    assert max(tracker.latest_bar_seen) < HOLDOUT_START
    assert ctx.registry.list_holdout_events() == []
    # 4 folds + full development + 3 spread levels + zero-cost + 2 parameter values = 11 runs, + 1 summary
    experiments = ctx.registry.list_experiments()
    assert len(experiments) == 12
    summary = ctx.registry.get_experiment(outcome.summary_experiment_id)
    assert summary["verdict"] == outcome.verdict and summary["status"] == "completed"
    assert summary["metrics"]["checks"] == json.loads(json.dumps(outcome.checks, default=str))  # why, recorded
    assert len(summary["metrics"]["component_experiments"]) == 11
    # Parameter runs use the development period only.
    assert {r["window"] for r in outcome.runs if r["group"] == "parameter_sensitivity"} == {"2024-01-01..2024-06-30"}
    # Cost sensitivity: zero-cost run has no spread cost; the base run does.
    by_label = {r["label"]: r["metrics"] for r in outcome.runs}
    assert by_label["validation, zero-cost comparison"]["total_spread_cost"] == 0
    assert by_label["validation, base costs"]["total_spread_cost"] > 0
    text = outcome.text_report.read_text()
    for section in ("VERDICT", "CRITERIA", "Uncertainty", "WEAKNESSES", "holdout", "NOT accessed"):
        assert section in text


def test_unapproved_strategy_gets_invalid(tmp_path: Path, ready_config_dir: Path) -> None:
    outcome = run_validation(_strategy(approved=False), _ctx(tmp_path, ready_config_dir), folds=2)
    assert outcome.verdict == "INVALID" and "not marked as approved" in outcome.reasons[0]


def test_proposals_outside_the_window_are_dropped(tmp_path: Path, ready_config_dir: Path) -> None:
    outcome = run_validation(_strategy(SeenTracker(extra_early_proposal=True)), _ctx(tmp_path, ready_config_dir), folds=2)
    # Every window with warm-up bars before it gets the planted early proposal dropped. The first
    # fold starts on the data's first day, so it has no warm-up and that proposal is genuinely inside.
    with_warmup = [r for r in outcome.runs if r.get("experiment_id") and not r["window"].startswith("2024-01-01")]
    assert with_warmup and all(r["proposals_outside_window_dropped"] == 1 for r in with_warmup)


def test_final_holdout_needs_confirmation_and_is_recorded(tmp_path: Path, ready_config_dir: Path) -> None:
    tracker = SeenTracker()
    ctx = _ctx(tmp_path, ready_config_dir)
    with pytest.raises(HoldoutAccessError):
        run_final_holdout_evaluation(_strategy(tracker), ctx, confirmation="go", reason="final")
    assert ctx.registry.list_holdout_events() == [] and tracker.latest_bar_seen == []

    outcome = run_final_holdout_evaluation(_strategy(tracker), ctx, FINAL_HOLDOUT_CONFIRMATION, "final evaluation")
    assert outcome.verdict in {"PASS", "FAIL", "INCONCLUSIVE"}
    assert [e["event_type"] for e in ctx.registry.list_holdout_events()] == ["accessed"]
    assert max(tracker.latest_bar_seen) >= HOLDOUT_START
    assert "FINAL HOLDOUT" in outcome.text_report.read_text()

    mark_holdout_contaminated(ctx.config.research.periods, ctx.registry, "strategy changed after viewing")
    with pytest.raises(HoldoutAccessError, match="contaminated"):
        run_final_holdout_evaluation(_strategy(tracker), ctx, FINAL_HOLDOUT_CONFIRMATION, "second try")
