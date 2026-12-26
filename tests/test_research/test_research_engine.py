"""The continuous research engine and its job queue.

Everything here runs on a SYNTHETIC M15 random walk with a fictional instrument and TEST-ONLY 2024 dates.
Nothing here is a result about gold.
"""

from __future__ import annotations

import fcntl
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from marketlab.config import ConfigError, load_config
from marketlab.research import catalog
from marketlab.research import engine as E
from marketlab.research.queue import QueueError, ResearchQueue
from marketlab.research.registry import ExperimentRegistry
from marketlab.strategies import templates as T
from tests.conftest import edit_yaml

DATASET = "synthetic-m15"
SCREEN_START, SCREEN_END = "2024-01-01", "2024-06-30"
VALIDATION_END = pd.Timestamp("2024-09-30", tz="UTC")
HOLDOUT_START = pd.Timestamp("2024-10-01", tz="UTC")


def m15_walk(seed: int = 3) -> pd.DataFrame:
    days = pd.bdate_range("2023-12-01", "2024-12-31")
    t = pd.Series([ts for d in days for ts in pd.date_range(f"{d.date()} 00:00", f"{d.date()} 23:45",
                                                            freq="15min", tz="UTC")])
    rng = np.random.default_rng(seed)
    scale = np.repeat(rng.uniform(0.5, 2.0, len(days)), 96)
    close = 2000 + np.cumsum(rng.normal(0, 0.8, len(t)) * scale)
    open_ = np.concatenate([[2000.0], close[:-1]])
    wick = np.abs(rng.normal(0, 0.4, len(t))) * scale
    return pd.DataFrame({"time_utc": t, "open": open_, "high": np.maximum(open_, close) + wick,
                         "low": np.minimum(open_, close) - wick, "close": close, "spread": np.nan})


BARS = m15_walk()


def plan_dict(**over) -> dict:
    plan = {
        "status": "fixed", "fixed_on": "2026-12-26", "approved_by": "unit test", "dataset_id": DATASET,
        "warmup_from": "2023-12-01", "screening": {"start": SCREEN_START, "end": SCREEN_END},
        "screening_rule": {"min_trades": 20, "min_profit_factor": 1.1, "min_expectancy_r": 0.02,
                           "max_drawdown_percent": 30.0, "consistency_windows": 5, "min_positive_windows": 4,
                           "stress_spread_multiplier": 1.5},
        "multiple_testing": {"family_alpha": 0.05, "validation_budget": 3},
        "validation_stress_multipliers": [1.5], "forward_test_min_trades": 50,
        "schedule": {"max_jobs_per_cycle": 3, "max_minutes_per_cycle": 20, "queued_screens": 2,
                     "stale_job_minutes": 60, "max_attempts": 2},
        "refinement": {"min_parent_trades": 30, "min_condition_trades": 10, "max_depth": 1},
    }
    for k, v in over.items():
        plan[k] = {**plan[k], **v} if isinstance(v, dict) and isinstance(plan.get(k), dict) else v
    return plan


@pytest.fixture
def engine_config_dir(ready_config_dir: Path) -> Path:
    edit_yaml(ready_config_dir / "research.yaml", lambda d: d.update({"automated_research": plan_dict()}))
    return ready_config_dir


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def make_ctx(tmp_path: Path, config_dir: Path, bars: pd.DataFrame = BARS, clock=None) -> E.EngineContext:
    db = tmp_path / "db.sqlite"
    loads = []

    def load():
        loads.append(1)
        return SimpleNamespace(dataset_id=DATASET, sha256="e" * 64, bars=bars.copy(), data_info={"test": True})

    ctx = E.EngineContext(load_config(config_dir), ExperimentRegistry(db),
                          ResearchQueue(db, clock=clock) if clock else ResearchQueue(db), tmp_path / "reports", load,
                          worker="test-worker")
    ctx._loads = loads  # type: ignore[attr-defined]
    return ctx


def candidate(q: ResearchQueue, spec: dict | None = None, parent: str | None = None) -> dict:
    spec = spec or E.coverage_specs()[0]
    return q.add_candidate(family=spec["family"], spec=spec, spec_hash=T.spec_hash(spec),
                           origin="refinement" if parent else "coverage", question="test question?",
                           difference="test difference", parent_id=parent)


# --- the queue ----------------------------------------------------------------------------------------------------


def test_research_history_can_never_be_edited_or_deleted(tmp_path: Path) -> None:
    q = ResearchQueue(tmp_path / "db.sqlite")
    c = candidate(q)
    job = q.enqueue("screen", c["candidate_id"], 1, "test")
    q.claim("w")
    q.log("cycle", "something happened")
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    for table, where in (("research_candidates", "1=1"), ("research_jobs", "1=1"), ("research_job_events", "1=1"),
                         ("research_activity", "1=1")):
        with pytest.raises(sqlite3.DatabaseError, match="permanent"):
            conn.execute(f"DELETE FROM {table} WHERE {where}")
        with pytest.raises(sqlite3.DatabaseError, match="permanent"):
            conn.execute(f"UPDATE {table} SET rowid = rowid WHERE {where}")
    assert job == 1


def test_the_same_rules_and_the_same_job_are_never_recorded_twice(tmp_path: Path) -> None:
    q = ResearchQueue(tmp_path / "db.sqlite")
    first = candidate(q)
    assert first["candidate_id"] == "C0001" and first["depth"] == 0
    assert candidate(q) is None                                   # identical rules: refused, nothing recorded
    child = candidate(q, {**first["spec"], "volatility_filter": "exclude_low"}, parent="C0001")
    assert child["candidate_id"] == "C0002" and child["depth"] == 1 and child["parent_id"] == "C0001"
    assert q.enqueue("screen", "C0001", 1, "a") == 1
    assert q.enqueue("screen", "C0001", 5, "again") is None
    assert q.enqueue("validate", "C0001", 1, "b") == 2
    assert len(q.list_candidates()) == 2 and len(q.jobs()) == 2


def test_claim_order_lifecycle_retries_and_giving_up(tmp_path: Path) -> None:
    q = ResearchQueue(tmp_path / "db.sqlite")
    for spec in E.coverage_specs()[:3]:
        candidate(q, spec)
    q.enqueue("screen", "C0001", 10, "low")
    q.enqueue("screen", "C0002", 50, "high")
    q.enqueue("screen", "C0003", 50, "high, later")
    order = []
    for _ in range(3):
        job = q.claim("w", max_attempts=2, exclude=frozenset(j.job_id for j in q.jobs(2) if j.attempts))
        order.append(job.candidate_id)
        assert {j.job_id: j.state for j in q.jobs(2)}[job.job_id] == "running"
        q.fail(job.job_id, "w", "boom")
    assert order == ["C0002", "C0003", "C0001"]                    # priority, then age (tried ones excluded)
    assert all(j.state == "queued" and j.attempts == 1 for j in q.jobs(2))
    job = q.claim("w", max_attempts=2)
    q.finish(job.job_id, "w", {"verdict": "FAIL"}, None)
    states = {j.candidate_id: j.state for j in q.jobs(2)}
    assert states["C0002"] == "done"
    for _ in range(2):                                             # C0003, then C0001: each fails its 2nd attempt
        q.fail(q.claim("w", max_attempts=2).job_id, "w", "boom again")
    assert {j.candidate_id: j.state for j in q.jobs(2)} == {"C0001": "gave up", "C0002": "done", "C0003": "gave up"}
    assert q.claim("w", max_attempts=2) is None
    with pytest.raises(QueueError, match="not running"):
        q.finish(1, "w", {}, None)


def test_a_job_whose_worker_died_is_abandoned_and_retried(tmp_path: Path) -> None:
    clock = Clock()
    q = ResearchQueue(tmp_path / "db.sqlite", clock=clock)
    candidate(q)
    q.enqueue("screen", "C0001", 1, "t")
    q.claim("dead-worker")
    clock.now += timedelta(minutes=59)
    assert q.recover_stale(60, "w") == []
    clock.now += timedelta(minutes=2)
    assert q.recover_stale(60, "w") == [1]
    job, = q.jobs()
    assert job.state == "queued" and job.last_event["event"] == "abandoned"
    assert q.claim("w").job_id == 1


# --- pure building blocks --------------------------------------------------------------------------------------------


def test_coverage_plan_is_fixed_unique_and_interleaved() -> None:
    specs = E.coverage_specs()
    assert specs == E.coverage_specs()
    assert len({T.spec_hash(s) for s in specs}) == len(specs) == 3 * 171
    assert [s["family"] for s in specs[:5]] == list(T.FAMILIES)
    first_round = specs[:171]
    assert {s["stop_atr"] for s in first_round} == {2.0} and {s["stop_atr"] for s in specs[171:]} == {1.0, 3.0}
    assert all(s["volatility_filter"] == "any" for s in specs)


def test_multiple_testing_bar_and_z_score_by_hand() -> None:
    assert E.required_z(0.05, 50) == pytest.approx(3.0902, abs=1e-4)
    assert E.required_z(0.05, 1) == pytest.approx(1.6449, abs=1e-4)
    # mean 0.5, sample sd 1 (values 1.5/-0.5 alternating, n = 4): z = 0.5 / (sd / 2)
    r = [1.5, -0.5, 1.5, -0.5]
    sd = float(np.std(r, ddof=1))
    assert E.z_score(r) == pytest.approx(0.5 / (sd / 2))
    assert E.z_score([1.0]) is None and E.z_score([0.3, 0.3]) is None


def rule():
    return load_config_plan().screening_rule


def load_config_plan():
    from marketlab.config import AutomatedResearch
    return AutomatedResearch.model_validate(plan_dict())


GOOD = {"trades": 20, "profit_factor": 1.1, "expectancy_r": 0.02, "max_drawdown_percent": 30.0}
WINDOWS_OK = [{"expectancy_r": 0.1}] * 4 + [{"expectancy_r": -0.1}]


def test_screening_verdict_at_each_boundary() -> None:
    assert E.judge_screening(GOOD, {"expectancy_r": 0.001}, WINDOWS_OK, rule())[0] == "PASS"
    for change in ({"profit_factor": 1.09}, {"expectancy_r": 0.019}, {"max_drawdown_percent": 30.01}):
        assert E.judge_screening({**GOOD, **change}, {"expectancy_r": 0.1}, WINDOWS_OK, rule())[0] == "FAIL"
    assert E.judge_screening(GOOD, {"expectancy_r": 0.0}, WINDOWS_OK, rule())[0] == "FAIL"
    three = [{"expectancy_r": 0.1}] * 3 + [{"expectancy_r": None}, {"expectancy_r": -0.1}]
    verdict, checks = E.judge_screening(GOOD, {"expectancy_r": 0.1}, three, rule())
    assert verdict == "FAIL" and [c["criterion"] for c in checks if not c["passed"]] == ["positive_windows"]
    assert E.judge_screening({**GOOD, "trades": 19}, {"expectancy_r": 0.1}, WINDOWS_OK, rule())[0] == "INCONCLUSIVE"


def test_validation_verdict_needs_criteria_z_bar_and_cost_stress() -> None:
    ok = [{"criterion": "min_trades", "passed": True}]
    need = E.required_z(0.05, 50)
    assert E.judge_validation("PASS", ok, need, need, {1.5: 0.01})[0] == "PASS"
    assert E.judge_validation("PASS", ok, need - 0.001, need, {1.5: 0.01})[0] == "FAIL"     # just under the bar
    assert E.judge_validation("PASS", ok, None, need, {1.5: 0.01})[0] == "FAIL"
    assert E.judge_validation("PASS", ok, 9.0, need, {1.5: 0.0})[0] == "FAIL"               # breaks even at 1.5x
    assert E.judge_validation("PASS", ok, 9.0, need, {1.5: None})[0] == "FAIL"
    assert E.judge_validation("FAIL", ok, 9.0, need, {1.5: 0.5})[0] == "FAIL"               # the fixed criteria first
    assert E.judge_validation("INCONCLUSIVE", ok, 9.0, need, {1.5: 0.5})[0] == "INCONCLUSIVE"
    verdict, checks = E.judge_validation("PASS", ok, 1.0, need, {1.5: 0.2})
    assert [c["criterion"] for c in checks if not c["passed"]] == ["multiple_testing_z"]


def test_window_results_split_trades_by_entry_time() -> None:
    from marketlab.config import Period
    trades = pd.DataFrame({"entry_time": pd.to_datetime(["2024-01-01 08:00", "2024-01-02 08:00", "2024-01-04 23:00"], utc=True),
                           "r_multiple": [1.0, -0.5, 2.0]})
    out = E.window_results(trades, Period(start="2024-01-01", end="2024-01-04"), 2)
    assert out == [{"window": "2024-01-01..2024-01-02", "trades": 2, "expectancy_r": 0.25},
                   {"window": "2024-01-03..2024-01-04", "trades": 1, "expectancy_r": 2.0}]


def labelled(vol: list[str], trend: list[str], r: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"volatility": vol, "trend_alignment": trend, "r_multiple": r})


def test_refinement_skips_the_losing_condition_only_when_the_rest_did_better() -> None:
    spec = E.coverage_specs()[0]                     # trend filter none, volatility any
    lab = labelled(["Low volatility"] * 12 + ["Normal volatility"] * 12, ["With a mild trend"] * 24,
                   [-0.5] * 12 + [0.2] * 12)
    best = E.refinement_for(spec, lab, 10)
    assert best["change"] == {"volatility_filter": "exclude_low"} and best["bad_trades"] == 12
    assert best["bad_mean"] == pytest.approx(-0.5) and best["rest_mean"] == pytest.approx(0.2)
    assert E.refinement_for(spec, lab, 13) is None                                   # too few losing trades
    few_kept = labelled(["Low volatility"] * 15 + ["Normal volatility"] * 8, ["With a mild trend"] * 23,
                        [-0.5] * 15 + [0.2] * 8)
    assert E.refinement_for(spec, few_kept, 10) is None                              # too few trades would be kept
    flat = labelled(lab["volatility"].tolist(), lab["trend_alignment"].tolist(), [-0.1] * 24)
    assert E.refinement_for(spec, flat, 10) is None                                  # the rest didn't do better
    # against-trend trades lose heavily: the trend filter gains more than the volatility one
    lab2 = labelled(["Low volatility"] * 10 + ["Normal volatility"] * 20,
                    ["With a mild trend"] * 10 + ["Against a strong trend"] * 10 + ["With a strong trend"] * 10,
                    [-0.1] * 10 + [-1.0] * 10 + [0.5] * 10)
    assert E.refinement_for(spec, lab2, 10)["change"] == {"trend_filter": "with"}
    already = {**spec, "volatility_filter": "exclude_high", "trend_filter": "with"}
    assert E.refinement_for(already, lab2, 10) is None                               # nothing left to add


def test_difference_text_names_the_closest_earlier_candidate(tmp_path: Path) -> None:
    q = ResearchQueue(tmp_path / "db.sqlite")
    specs = E.coverage_specs()
    first = candidate(q, specs[0])
    assert "first breakout" in E.difference_text(specs[0], [])
    other = {**specs[0], "target_r": 2.0}
    assert E.difference_text(other, [first]) == "Closest earlier candidate: C0001. Differs only in: target 0.5R -> 2R."


# --- real runs on synthetic data ---------------------------------------------------------------------------------------


def test_a_cycle_screens_records_everything_and_never_reaches_the_holdout(tmp_path: Path, engine_config_dir: Path) -> None:
    ctx = make_ctx(tmp_path, engine_config_dir)
    seen = []
    real = T.generate

    def spy(bars, spec, label="candidate"):
        seen.append((bars["time_utc"].min(), bars["time_utc"].max()))
        return real(bars, spec, label)

    import marketlab.research.engine as engine_module
    engine_module.T.generate = spy
    try:
        report = E.run_cycle(ctx)
    finally:
        engine_module.T.generate = real
    assert report.planned["hypotheses"] == 2 and len(report.ran) == 3      # 2 planned + 1 topped up, limit 3
    assert report.stopped_because == "job limit (3) reached"
    assert max(hi for _, hi in seen) <= pd.Timestamp(SCREEN_END, tz="UTC") + pd.Timedelta(days=1)
    assert min(lo for lo, _ in seen) >= pd.Timestamp("2023-12-01", tz="UTC")
    experiments = ctx.registry.list_experiments()
    assert len(experiments) == 3 * 3                                    # per screening: summary + base + 1.5x spread
    assert all(e["status"] == "completed" for e in experiments)
    assert ctx.registry.list_holdout_events() == []
    groups = catalog.group_experiments(experiments)
    assert len(groups) == 3 and {g.kind for g in groups} == {catalog.KIND_AUTOMATED}
    assert all(len(g.members) == 2 for g in groups)
    done = [j for j in ctx.queue.jobs() if j.state == "done"]
    assert len(done) == 3 and all(j.last_event["result"]["stage"] == "screening" for j in done)
    kinds = [a["kind"] for a in ctx.queue.activity()]
    assert kinds[0] == "cycle" and kinds.count("screening") == 3
    assert ctx.dataset().bars["time_utc"].max() < HOLDOUT_START        # the holdout is cut away at load


def test_the_loaded_bars_are_cut_before_the_holdout_and_after_the_warm_up(tmp_path: Path, engine_config_dir: Path) -> None:
    ctx = make_ctx(tmp_path, engine_config_dir)
    bars = ctx.dataset().bars
    assert bars["time_utc"].min() >= pd.Timestamp("2023-12-01", tz="UTC")
    assert bars["time_utc"].max() < HOLDOUT_START and BARS["time_utc"].max() >= HOLDOUT_START
    wrong = make_ctx(tmp_path / "x", engine_config_dir)
    wrong.load_bars = lambda: SimpleNamespace(dataset_id="other", sha256="e", bars=BARS, data_info={})
    with pytest.raises(E.EngineNotReady, match="names dataset"):
        wrong.dataset()


def test_validation_stage_applies_criteria_cost_stress_and_the_multiple_testing_bar(tmp_path: Path, engine_config_dir: Path) -> None:
    ctx = make_ctx(tmp_path, engine_config_dir)
    c = candidate(ctx.queue)
    result, summary_id = E.validate(ctx, c)
    names = [ch["criterion"] for ch in result["checks"]]
    assert names[-2:] == ["multiple_testing_z", "expectancy_above_zero_at_1.5x_spread"]
    assert result["required_z"] == pytest.approx(E.required_z(0.05, 3))
    assert [row["spread_multiplier"] for row in result["cost_sensitivity"]] == [1.0, 1.5, 2.0]
    summary = ctx.registry.get_experiment(summary_id)
    assert summary["verdict"] == result["verdict"] and "stage 2 of 3" in summary["validation_status"]
    runs = [ctx.registry.get_experiment(i) for i in result["component_experiments"]]
    assert all(str(r["date_range_end"]) <= "2024-09-30" for r in runs)
    # the z in the verdict is the one computed from the base-cost run's recorded trades
    base_id = result["component_experiments"][0]
    trades = pd.read_csv(next((tmp_path / "reports").rglob(f"{base_id}.trades.csv")))
    assert result["z"] == pytest.approx(E.z_score(trades["r_multiple"].astype(float).tolist()))
    z_check, = [ch for ch in result["checks"] if ch["criterion"] == "multiple_testing_z"]
    assert z_check["actual"] == result["z"]
    passed = all(ch["passed"] for ch in result["checks"])
    assert result["passed"] == (passed and result["verdict"] == "PASS")


# --- planning, budget and failures (stage functions replaced by fakes) ---------------------------------------------------


@dataclass
class FakeStages:
    screen_z: dict
    fail_screen: set
    calls: list

    def screen(self, ctx, c):
        self.calls.append(("screen", c["candidate_id"]))
        if c["candidate_id"] in self.fail_screen:
            raise RuntimeError("synthetic crash")
        z = self.screen_z.get(c["candidate_id"])
        return ({"stage": "screening", "verdict": "PASS" if z else "FAIL", "passed": bool(z), "z": z, "checks": [],
                 "headline": {"trades": 10}}, "summary")

    def validate(self, ctx, c):
        self.calls.append(("validate", c["candidate_id"]))
        return ({"stage": "validation", "verdict": "FAIL", "passed": False, "z": 1.0, "checks": [],
                 "headline": {"trades": 10}}, "summary")


@pytest.fixture
def fake(monkeypatch):
    stages = FakeStages({"C0002": 2.0, "C0003": 5.0, "C0004": 1.0, "C0005": 3.0}, set(), [])
    monkeypatch.setattr(E, "screen", stages.screen)
    monkeypatch.setattr(E, "validate", stages.validate)
    monkeypatch.setattr(E, "coverage_specs", _six)
    return stages


def _six():
    """Six breakout hypotheses that differ only in their target (C0001..C0006)."""
    base = {"template_version": "1", "family": "breakout", "params": {"lookback_bars": 16}, "session": "london",
            "trend_filter": "none", "volatility_filter": "any", "stop_atr": 2.0}
    return [T.check_spec({**base, "target_r": t}) for t in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)]


def test_validations_wait_for_screening_then_go_best_first_within_the_budget(tmp_path, engine_config_dir, fake):
    edit_yaml(engine_config_dir / "research.yaml", lambda d: d["automated_research"]["schedule"].update(
        {"max_jobs_per_cycle": 20, "queued_screens": 2}))
    ctx = make_ctx(tmp_path, engine_config_dir)
    report = E.run_cycle(ctx)
    screens = [c for k, c in fake.calls if k == "screen"]
    validations = [c for k, c in fake.calls if k == "validate"]
    assert screens == ["C0001", "C0002", "C0003", "C0004", "C0005", "C0006"]
    first_validation = fake.calls.index(("validate", validations[0]))
    assert first_validation == 6                                           # only after every screening finished
    assert validations == ["C0003", "C0005", "C0002"]                      # z 5, 3, 2: best first; budget 3
    budget_notes = [a for a in ctx.queue.activity() if a["kind"] == "budget"]
    assert len(budget_notes) == 1 and "C0004" in budget_notes[0]["message"]
    rows = {r["candidate"]: r["status"] for r in E.candidate_rows(ctx.queue, 2, 3)}
    assert rows["C0004"] == "Passed screening: validation budget used up"
    assert rows["C0003"] == "Rejected at validation" and rows["C0001"] == "Rejected at screening"
    assert report.stopped_because == "nothing left to run"
    assert ctx.queue.activity(2)[1]["kind"] == "idle" or any(a["kind"] == "idle" for a in ctx.queue.activity())
    # a second cycle has nothing to do and doesn't repeat the idle note
    E.run_cycle(ctx)
    assert sum(1 for a in ctx.queue.activity() if a["kind"] == "idle") == 1
    ov = E.overview(ctx.queue, 2, 3)
    assert ov["budget_used"] == 3 and ov["rejected"] == 5 and ov["candidates"] == 6 and ov["jobs_queued"] == 0


def test_a_crashing_job_is_recorded_retried_and_given_up(tmp_path, engine_config_dir, fake):
    fake.fail_screen.add("C0001")
    ctx = make_ctx(tmp_path, engine_config_dir)
    E.run_cycle(ctx)
    assert [c for k, c in fake.calls if c == "C0001"] == ["C0001"]       # not retried within the same cycle
    E.run_cycle(ctx)
    attempts = [c for k, c in fake.calls if c == "C0001"]
    assert len(attempts) == 2                                              # max_attempts = 2
    job = next(j for j in ctx.queue.jobs(2) if j.candidate_id == "C0001")
    assert job.state == "gave up" and "synthetic crash" in job.last_event["message"]
    assert any(a["kind"] == "failed" and "C0001" in a["message"] for a in ctx.queue.activity())
    assert {r["candidate"]: r["status"] for r in E.candidate_rows(ctx.queue, 2, 3)}["C0001"] == "Job failed every attempt"


def test_only_one_cycle_runs_at_a_time(tmp_path, engine_config_dir, fake):
    ctx = make_ctx(tmp_path, engine_config_dir)
    lock = tmp_path / "lock"
    with open(lock, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = E.run_cycle(ctx, lock_path=lock)
    assert report.stopped_because == "another research cycle is still running" and fake.calls == []
    assert E.run_cycle(ctx, lock_path=lock).ran


def test_learning_queues_one_refined_child_first_and_never_a_grandchild(tmp_path, engine_config_dir, monkeypatch):
    ctx = make_ctx(tmp_path, engine_config_dir)
    parent = candidate(ctx.queue)
    trades = pd.DataFrame({"r_multiple": [0.1] * 40})
    monkeypatch.setattr(E.conditions, "label_entry_conditions", lambda t, b: t)
    def suggest(spec, lab, n):     # the parent gets a volatility filter; anything else would get a trend filter
        change = {"volatility_filter": "exclude_low"} if spec["volatility_filter"] == "any" else {"trend_filter": "with"}
        return {"change": change, "words": "low-volatility days", "gain": 1.0, "bad_trades": 12, "bad_mean": -0.4,
                "rest_trades": 28, "rest_mean": 0.1}

    monkeypatch.setattr(E, "refinement_for", suggest)
    child_id = E.refine(ctx, parent, trades, BARS)
    child = ctx.queue.get_candidate(child_id)
    assert child["parent_id"] == parent["candidate_id"] and child["depth"] == 1 and child["origin"] == "refinement"
    assert child["spec"] == {**parent["spec"], "volatility_filter": "exclude_low"}
    assert "only validation can judge it" in child["question"]
    job, = [j for j in ctx.queue.jobs() if j.candidate_id == child_id]
    assert job.priority == E.PRIORITY_REFINEMENT > E.PRIORITY_COVERAGE
    assert E.refine(ctx, child, trades, BARS) is None                       # max_depth 1: no grandchild (new rules)
    assert len(ctx.queue.list_candidates()) == 2
    assert E.refine(ctx, parent, trades, BARS) is None                      # same child rules again: not recorded twice
    assert E.refine(ctx, parent, trades.iloc[:29], BARS) is None            # too few parent trades (30 needed)


# --- the fixed plan in research.yaml -------------------------------------------------------------------------------------


@pytest.mark.parametrize("change, message", [
    ({"screening": {"start": "2024-01-01", "end": "2024-07-01"}}, "must end before the validation period"),
    ({"warmup_from": "2024-01-02"}, "warmup_from must be on or before"),
    ({"screening_rule": {"min_positive_windows": 6}}, "can't exceed"),
    ({"validation_stress_multipliers": [1.0]}, "above 1"),
])
def test_the_plan_refuses_unsafe_dates_and_rules(ready_config_dir: Path, change, message) -> None:
    edit_yaml(ready_config_dir / "research.yaml", lambda d: d.update({"automated_research": plan_dict(**change)}))
    with pytest.raises(ConfigError, match=message):
        load_config(ready_config_dir)


def test_the_plan_may_not_touch_the_holdout(ready_config_dir: Path) -> None:
    def research(d):
        d["periods"]["validation"] = {"start": None, "end": None}
        d["periods"]["holdout"] = {"start": "2024-06-01", "end": "2024-12-31"}
        d["periods"]["development"] = {"start": "2024-01-01", "end": "2024-05-31"}
        d["automated_research"] = plan_dict()
    edit_yaml(ready_config_dir / "research.yaml", research)
    with pytest.raises(ConfigError, match="touches the final holdout"):
        load_config(ready_config_dir)


def test_the_real_plan_is_fixed_and_uses_the_long_history() -> None:
    plan = load_config().research.automated_research
    assert plan.status == "fixed" and str(plan.fixed_on) == "2026-12-26"
    assert plan.multiple_testing.validation_budget == 50 and plan.multiple_testing.family_alpha == 0.05
    assert (str(plan.screening.start), str(plan.screening.end)) == ("2020-05-04", "2025-04-09")
    assert plan.dataset_id == "XAUUSD_M15_be69624cea_e838f8f7"


def test_a_learning_step_error_is_recorded_and_the_screening_result_stands(tmp_path, engine_config_dir, monkeypatch):
    ctx = make_ctx(tmp_path, engine_config_dir)
    c = candidate(ctx.queue)
    monkeypatch.setattr(E, "refine", lambda *a: (_ for _ in ()).throw(KeyError("broken learning")))
    result, summary_id = E.screen(ctx, c)
    assert result["verdict"] in ("FAIL", "INCONCLUSIVE") and "broken learning" in result["refinement_error"]
    assert ctx.registry.get_experiment(summary_id)["status"] == "completed"
    assert any(a["kind"] == "failed" and "learning step" in a["message"] for a in ctx.queue.activity())
