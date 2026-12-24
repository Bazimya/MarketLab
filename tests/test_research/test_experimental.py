"""Experimental strategy versions: permanent records, checked changes, filters without look-ahead,
validation as experimental, the holdout barrier, owner decisions and side-by-side comparison.

The price data is the synthetic random walk from test_validation; nothing here says anything about a real strategy.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from marketlab.research import catalog, experimental as ex, insights
from marketlab.research.holdout import FINAL_HOLDOUT_CONFIRMATION
from marketlab.research.registry import ExperimentRegistry, RegistryError
from marketlab.research.validation import (
    StrategyUnderTest,
    ValidationNotReadyError,
    run_final_holdout_evaluation,
    run_validation,
)
from marketlab.signals import TradeProposal
from marketlab.strategies import mlh2
from tests.test_research.test_validation import BARS, SeenTracker, _ctx

SKIP_STRONG = {"feature": "trend_alignment", "conditions": ["With a strong trend"]}


def _registry(tmp_path: Path) -> ExperimentRegistry:
    return ExperimentRegistry(tmp_path / "db.sqlite")


# --- permanent records -------------------------------------------------------------------------------------------


def test_versions_are_numbered_and_can_never_be_changed(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    first = ex.create_version(reg, "MLH-2", "skip_condition", SKIP_STRONG, "strong-trend trades looked weak",
                              {"source": "development period"})
    second = ex.create_version(reg, "MLH-2", "parameters", {"params": {"stop_atr": 1.5}}, "wider stop")
    assert (first["version"], second["version"]) == ("0.1-x1", "0.1-x2")
    assert first["version_id"] == "MLH-2 v0.1-x1" and first["evidence"] == {"source": "development period"}
    assert "Skip the original's trades" in ex.describe_change(first["change_type"], first["change"])

    import sqlite3
    conn = sqlite3.connect(reg.db_path, isolation_level=None)   # autocommit: a refused statement leaves no lock
    for sql in ("UPDATE strategy_versions SET reason = 'x'", "DELETE FROM strategy_versions"):
        with pytest.raises(sqlite3.DatabaseError, match="strategy version"):
            conn.execute(sql)
    reg.record_version_event(first["version_id"], "validated", "verdict FAIL")
    for sql in ("UPDATE strategy_version_events SET note = 'x'", "DELETE FROM strategy_version_events"):
        with pytest.raises(sqlite3.DatabaseError, match="permanent history"):
            conn.execute(sql)
    conn.close()
    with pytest.raises(RegistryError, match="no strategy version"):
        reg.record_version_event("MLH-2 v9.9-x9", "validated")


@pytest.mark.parametrize("change_type, change, message", [
    ("skip_condition", {"feature": "moon_phase", "conditions": ["full"]}, "unknown condition"),
    ("skip_condition", {"feature": "trend_alignment", "conditions": []}, "at least one"),
    ("skip_condition", {"feature": "weekday", "conditions": ["Funday"]}, "unknown value"),
    ("skip_condition", {"feature": "volatility", "conditions": list(ex.CONDITION_VALUES["volatility"])}, "no trades"),
    ("parameters", {"params": {}}, "at least one"),
    ("parameters", {"params": {"secret_sauce": 1}}, "no parameter"),
    ("parameters", {"params": {"stop_atr": mlh2.DEFAULT_PARAMS["stop_atr"]}}, "unchanged"),
    ("parameters", {"params": {"stop_atr": -1.0}}, "refuses"),
    ("rewrite_rules", {}, "unknown kind"),
])
def test_bad_changes_are_refused_with_a_reason(tmp_path: Path, change_type, change, message) -> None:
    with pytest.raises(ex.ExperimentalVersionError, match=message):
        ex.create_version(_registry(tmp_path), "MLH-2", change_type, change, "a reason")
    assert _registry(tmp_path).list_strategy_versions() == []


def test_a_reason_and_an_approved_base_are_required(tmp_path: Path) -> None:
    with pytest.raises(ex.ExperimentalVersionError, match="say why"):
        ex.create_version(_registry(tmp_path), "MLH-2", "skip_condition", SKIP_STRONG, "  ")
    with pytest.raises(ex.ExperimentalVersionError, match="not an approved strategy"):
        ex.create_version(_registry(tmp_path), "EDGE-2.1", "skip_condition", SKIP_STRONG, "why")


# --- owner decisions ---------------------------------------------------------------------------------------------


def test_status_follows_events_and_approval_needs_a_test_first(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    vid = ex.create_version(reg, "MLH-2", "skip_condition", SKIP_STRONG, "why")["version_id"]
    assert ex.versions(reg)[0].status == "proposed"
    with pytest.raises(ex.ExperimentalVersionError, match="after it has been tested"):
        ex.record_decision(reg, vid, "approved", "looks good")
    with pytest.raises(ex.ExperimentalVersionError, match="short note"):
        ex.record_decision(reg, vid, "rejected", "")
    reg.record_version_event(vid, "validated", "verdict PASS")
    assert ex.versions(reg)[0].status == "validated"
    ex.record_decision(reg, vid, "keep_researching", "too few trades")
    ex.record_decision(reg, vid, "approved", "convinced")
    view = ex.versions(reg)[0]
    assert view.status == "approved" and view.status_text == "Approved by you"
    assert [e["event"] for e in view.events] == ["validated", "keep_researching", "approved"]  # full history kept


def test_built_version_is_experimental_and_approved_only_after_owner_approval(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    record = ex.create_version(reg, "MLH-2", "skip_condition", SKIP_STRONG, "why")
    built = ex.build_strategy(record, reg.list_version_events(record["version_id"]))
    assert built.experimental and not built.approved
    assert (built.name, built.version) == ("MLH-2", "0.1-x1")
    assert built.definition["change_text"].startswith("Skip the original's trades")
    reg.record_version_event(record["version_id"], "validated")
    reg.record_version_event(record["version_id"], "approved", "ok")
    assert ex.build_strategy(record, reg.list_version_events(record["version_id"])).approved

    stale = {**record, "base_version": "0.0"}
    with pytest.raises(ex.ExperimentalVersionError, match="approved version is now"):
        ex.build_strategy(stale, [])


def test_parameter_version_runs_the_original_rules_with_new_values(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    record = ex.create_version(reg, "MLH-2", "parameters", {"params": {"stop_atr": 1.5}}, "why")
    built = ex.build_strategy(record, [])
    assert built.params["stop_atr"] == 1.5 and built.generate is mlh2.generate


def test_warmup_covers_the_history_the_condition_needs() -> None:
    record = {"version_id": "MLH-2 v0.1-x1", "base_name": "MLH-2", "base_version": mlh2.VERSION, "version": "0.1-x1",
              "label": "l", "change_type": "skip_condition", "reason": "r", "evidence": {},
              "change": {"feature": "volatility", "conditions": ["High volatility"]}}
    built = ex.build_strategy(record, [])
    assert built.warmup_bars >= (14 + 1 + 250) * 96          # at least that many completed days of M15 bars
    assert built.warmup_bars >= mlh2.strategy_under_test().warmup_bars


# --- the filter ----------------------------------------------------------------------------------------------------


def _proposals_at(times: list[str], direction: str = "long") -> list[TradeProposal]:
    return [TradeProposal(pd.Timestamp(t, tz="UTC"), direction, stop_price=1.0) for t in times]


def test_skip_filter_removes_exactly_the_named_condition() -> None:
    # 2024-03-04 is a Monday; 10:00 UTC signal -> planned entry 11:00 UTC = 11:00 London (winter time).
    proposals = _proposals_at(["2024-03-04 10:00", "2024-03-05 10:00", "2024-03-11 10:00"])
    generate = ex.skip_filter(lambda bars, params: proposals, "weekday", ["Monday"], minutes=60)
    kept = generate(BARS, {})
    assert [p.signal_time.day for p in kept] == [5]
    hour_filter = ex.skip_filter(lambda bars, params: proposals, "entry_hour", ["11:00"], minutes=60)
    assert hour_filter(BARS, {}) == []


def test_condition_decision_uses_no_future_bars() -> None:
    times = BARS["time_utc"]
    picks = [t for t in times[times.dt.hour == 9] if t.month in (3, 6, 9, 11)][::7]
    proposals = [TradeProposal(t, d, stop_price=1.0) for t, d in zip(picks, ["long", "short"] * len(picks))]
    full = ex.label_proposals(proposals, BARS, minutes=60)
    for i, p in enumerate(proposals):
        known = BARS[BARS["time_utc"] <= p.signal_time]           # nothing after the signal bar exists
        alone = ex.label_proposals([p], known, minutes=60)
        assert alone["trend_alignment"].iloc[0] == full["trend_alignment"].iloc[i]
        assert alone["volatility"].iloc[0] == full["volatility"].iloc[i]
    assert full["trend_alignment"].nunique() >= 3                  # the test covers several different labels


def test_the_last_bar_of_an_unfinished_day_is_not_used() -> None:
    # A daily bar ends 17:00 New York = 22:00 UTC in February. A signal on the 20:00 UTC bar is decided at
    # 21:00 UTC, while the day still has one bar to go. Crashing that last bar must not change the decision.
    signal = pd.Timestamp("2024-02-14 20:00", tz="UTC")
    proposals = [TradeProposal(signal, "long", stop_price=1.0), TradeProposal(signal, "short", stop_price=1.0)]
    crashed = BARS.copy()
    last = crashed["time_utc"] == pd.Timestamp("2024-02-14 21:00", tz="UTC")
    assert last.sum() == 1
    crashed.loc[last, ["high", "close"]] = 3000.0              # against the (down) trend, so the label would flip
    before = ex.label_proposals(proposals, BARS, 60)
    after = ex.label_proposals(proposals, crashed, 60)
    assert after[["trend_alignment", "volatility"]].equals(before[["trend_alignment", "volatility"]])


def test_trend_labels_with_the_warmup_equal_labels_on_all_the_data() -> None:
    warm = int(ex.condition_warmup_days("trend_alignment") * 24 * 1.5)
    start = BARS.index[BARS["time_utc"] >= pd.Timestamp("2024-08-01", tz="UTC")][0]
    window = BARS.iloc[start - warm:].reset_index(drop=True)
    picks = [t for t in BARS["time_utc"] if t >= pd.Timestamp("2024-08-01", tz="UTC") and t.hour == 9][::5]
    proposals = [TradeProposal(t, "long", stop_price=1.0) for t in picks]
    assert ex.label_proposals(proposals, window, 60)["trend_alignment"].tolist() == \
        ex.label_proposals(proposals, BARS, 60)["trend_alignment"].tolist()


# --- validation and the holdout --------------------------------------------------------------------------------------


def _experimental(approved: bool = False) -> StrategyUnderTest:
    return StrategyUnderTest("SYNTHETIC-TEST", "0.0.1-x1", SeenTracker(), {"k": 3.0}, warmup_bars=10,
                             approved=approved, experimental=True,
                             definition={"label": "test version", "base": "SYNTHETIC-TEST v0.0.1",
                                         "change_text": "skip something", "reason": "a test"})


def test_experimental_version_is_judged_but_labelled_as_experimental(tmp_path: Path, ready_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, ready_config_dir)
    outcome = run_validation(_experimental(), ctx, folds=2)
    assert outcome.verdict in {"PASS", "FAIL", "INCONCLUSIVE"}           # judged on the fixed criteria, not INVALID
    assert any("EXPERIMENTAL" in r and "in-sample" in r for r in outcome.reasons)
    summary = ctx.registry.get_experiment(outcome.summary_experiment_id)
    assert summary["validation_status"].startswith("EXPERIMENTAL")
    assert summary["metrics"]["experimental_version"]["label"] == "test version"
    assert "EXPERIMENTAL:      test version" in outcome.text_report.read_text()
    assert ctx.registry.list_holdout_events() == []


def test_unapproved_version_cannot_open_the_final_holdout(tmp_path: Path, ready_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, ready_config_dir)
    strategy = _experimental()
    with pytest.raises(ValidationNotReadyError, match="not approved"):
        run_final_holdout_evaluation(strategy, ctx, FINAL_HOLDOUT_CONFIRMATION, "try it")
    assert ctx.registry.list_holdout_events() == [] and strategy.generate.latest_bar_seen == []
    assert ctx.registry.list_experiments() == []


def test_validation_uses_counts_versions_judged_on_the_same_period(tmp_path: Path, ready_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, ready_config_dir)
    run_validation(StrategyUnderTest("SYNTHETIC-TEST", "0.0.1", SeenTracker(), {"k": 3.0}, 10, approved=True), ctx, folds=2)
    run_validation(_experimental(), ctx, folds=2)
    run_validation(_experimental(), ctx, folds=2)                       # a repeat of the same version counts once
    uses = ex.validation_uses(ctx.registry.list_experiments(), "SYNTHETIC-TEST", "2024-01-01", "2024-09-30")
    assert uses == ["0.0.1", "0.0.1-x1"]
    assert ex.validation_uses(ctx.registry.list_experiments(), "SYNTHETIC-TEST", "2024-01-01", "2024-08-31") == []


def test_side_by_side_comparison(tmp_path: Path, ready_config_dir: Path) -> None:
    ctx = _ctx(tmp_path, ready_config_dir)
    a = run_validation(StrategyUnderTest("SYNTHETIC-TEST", "0.0.1", SeenTracker(), {"k": 3.0}, 10, approved=True), ctx, folds=2)
    b = run_validation(_experimental(), ctx, folds=2)
    groups = catalog.group_experiments(ctx.registry.list_experiments())
    original = insights.latest_validation(groups, "SYNTHETIC-TEST v0.0.1")
    candidate = insights.latest_validation(groups, "SYNTHETIC-TEST v0.0.1-x1")
    assert (original.group_id, candidate.group_id) == (a.summary_experiment_id, b.summary_experiment_id)
    assert insights.comparison_problems(original, candidate) == []
    rows = insights.compare_versions(original, candidate)
    trades = next(r for r in rows if r["key"] == "trades" and r["period"].startswith("Validation period (out"))
    head = a.summary["headline"]["trades"], b.summary["headline"]["trades"]
    assert (trades["original"], trades["experimental"]) == head and trades["change"] == head[1] - head[0]
    assert any(r["period"].startswith("Development period (in-sample") for r in rows)
    rows_by_board = {r.strategy: r.experimental for r in insights.scoreboard(groups)}
    assert rows_by_board == {"SYNTHETIC-TEST v0.0.1": False, "SYNTHETIC-TEST v0.0.1-x1": True}
