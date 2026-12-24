"""Improvement proposals: which ideas are listed and how they are labelled, the fixed success rule,
turning an idea into a version, dismissals, and the track record. Hand-made trades only."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from marketlab.research import catalog, experimental as ex, proposals as pr
from marketlab.research.registry import ExperimentRegistry
from marketlab.strategies import mlh2

G = "g1"


def _labelled(groups: dict[str, list[float]]) -> pd.DataFrame:
    """Trades with a trend label per group; every other condition column is constant (so never an idea)."""
    rows = []
    for label, rs in groups.items():
        for r in rs:
            rows.append({"r_multiple": r, "net_pnl": r * 10, "trend_alignment": label, "volatility": "Normal volatility",
                         "weekday": "Tuesday", "entry_hour": "08:00"})
    return pd.DataFrame(rows)


def _run(notes: str, metrics: dict, window: str = "2025-04-10..2026-02-16") -> dict:
    return {"experiment_id": notes.split()[1] + str(abs(hash(notes)) % 10_000), "notes": f"M5 {notes} (validation summary {G})",
            "metrics": {**metrics, "data_info": {"evaluated_window": window}}, "status": "completed",
            "created_at": "2026-12-24T10:00:00", "strategy_name": "MLH-2", "strategy_version": "0.1",
            "date_range_start": "2022-09-19", "date_range_end": "2026-02-16"}


def _group(strategy: str, members: list[dict], gid: str = G, verdict: str = "PASS") -> catalog.ExperimentGroup:
    return catalog.ExperimentGroup(group_id=gid, kind=catalog.KIND_VALIDATION, name="v", created_at="2026-12-24T10:00",
                                   strategy=strategy, dataset_id="ds", status="completed", verdict=verdict,
                                   period="2022-09-19 to 2026-02-16", summary={"metrics": {}}, members=members)


DEV = _run("development (full)", {"trades": 600, "expectancy_r": -0.01})


# --- condition ideas ------------------------------------------------------------------------------------------------


def test_a_losing_condition_becomes_an_exploratory_idea_with_hand_checked_numbers() -> None:
    # 40 trades at -0.10 R and 40 at +0.10 R: overall 0.00 R; skipping the first leaves +0.10 R (gain 0.10 R).
    lab = _labelled({"With a strong trend": [-1.1, 0.9] * 20, "With a mild trend": [1.1, -0.9] * 20})
    [idea] = pr.condition_ideas("MLH-2", lab, _group("MLH-2 v0.1", [DEV]))
    assert idea.strength == pr.EXPLORATORY and idea.change == {"feature": "trend_alignment",
                                                               "conditions": ["With a strong trend"]}
    assert idea.before == {"trades": 80, "mean_r": pytest.approx(0.0)}
    assert idea.after == {"trades": 40, "mean_r": pytest.approx(0.10)}
    assert idea.gain_r == pytest.approx(0.10)
    assert idea.evidence["condition_average_r"] == pytest.approx(-0.10)
    assert "in-sample" in idea.evidence["source"] and DEV["experiment_id"] in idea.evidence["source"]


def test_a_clear_weakness_is_supported() -> None:
    lab = _labelled({"With a strong trend": [-1.0] * 35 + [0.5] * 5, "With a mild trend": [1.0, -0.5] * 20})
    [idea] = pr.condition_ideas("MLH-2", lab, _group("MLH-2 v0.1", [DEV]))
    assert idea.strength == pr.SUPPORTED and "finding" in idea.evidence["strength"]


@pytest.mark.parametrize("groups", [
    {"With a strong trend": [-1.1, 0.9] * 10, "With a mild trend": [1.1, -0.9] * 20},       # 20 trades: too few
    {"With a strong trend": [-0.99, 0.97] * 20, "With a mild trend": [1.0, -0.98] * 20},    # gap 0.02 R < 0.05
    {"With a strong trend": [1.2, -0.8] * 20, "With a mild trend": [1.5, -0.5] * 20},       # worse, but positive
    {"No trend data yet": [-1.0] * 40, "With a mild trend": [1.1, -0.9] * 20},              # warm-up artefact
])
def test_no_idea_without_the_evidence(groups) -> None:
    assert pr.condition_ideas("MLH-2", _labelled(groups), _group("MLH-2 v0.1", [DEV])) == []


# --- parameter ideas ------------------------------------------------------------------------------------------------


def test_parameter_ideas_only_for_clearly_better_grid_values() -> None:
    runs = [DEV,
            _run("parameter stop_atr=1.5", {"trades": 500, "expectancy_r": 0.05}),          # +0.06 R: an idea
            _run("parameter stop_atr=0.5", {"trades": 700, "expectancy_r": 0.03}),          # +0.04 R: not enough
            _run("parameter entry_time=07:00", {"trades": 20, "expectancy_r": 0.50}),       # too few trades
            _run("parameter stop_atr=9.9", {"trades": 500, "expectancy_r": 0.90})]          # not in the grid
    [idea] = pr.parameter_ideas("MLH-2", _group("MLH-2 v0.1", runs))
    assert idea.change == {"params": {"stop_atr": 1.5}} and idea.strength == pr.EXPLORATORY
    assert idea.gain_r == pytest.approx(0.06)
    assert idea.evidence["values_tried_for_this_parameter"] == len(mlh2.SENSITIVITY_GRID["stop_atr"])


def test_rank_supported_first_then_largest_gain_and_no_duplicates() -> None:
    def idea(key, strength, gain):
        return pr.Idea(key, "MLH-2", "0.1", "parameters", {}, key, "", strength, "", {}, {"trades": 1, "mean_r": 0.0},
                       {"trades": 1, "mean_r": gain})
    ranked = pr.rank([idea("a", pr.EXPLORATORY, 0.3), idea("b", pr.SUPPORTED, 0.1), idea("c", pr.EXPLORATORY, 0.5),
                      idea("a", pr.EXPLORATORY, 0.9)])
    assert [i.key for i in ranked] == ["b", "c", "a"]


def test_still_losing_flags_ideas_that_only_lose_less() -> None:
    lab = _labelled({"With a strong trend": [-1.3, 0.7] * 20, "With a mild trend": [0.9, -1.1] * 20})
    [idea] = pr.condition_ideas("MLH-2", lab, _group("MLH-2 v0.1", [DEV]))       # -0.30 R skipped, -0.10 R left
    assert idea.after["mean_r"] == pytest.approx(-0.10) and pr.still_losing(idea)
    assert not pr.still_losing(_idea())


def test_keys_are_stable_and_ignore_order() -> None:
    a = pr.proposal_key("MLH-2", "0.1", "skip_condition", {"feature": "weekday", "conditions": ["Monday", "Friday"]})
    b = pr.proposal_key("MLH-2", "0.1", "skip_condition", {"conditions": ["Friday", "Monday"], "feature": "weekday"})
    assert a == b and a != pr.proposal_key("MLH-2", "0.2", "skip_condition",
                                           {"feature": "weekday", "conditions": ["Monday", "Friday"]})


# --- decisions -------------------------------------------------------------------------------------------------------


def _idea() -> pr.Idea:
    lab = _labelled({"With a strong trend": [-1.1, 0.9] * 20, "With a mild trend": [1.1, -0.9] * 20})
    return pr.condition_ideas("MLH-2", lab, _group("MLH-2 v0.1", [DEV]))[0]


def test_turning_an_idea_into_a_version_fixes_the_prediction_and_happens_once(tmp_path: Path) -> None:
    reg = ExperimentRegistry(tmp_path / "db.sqlite")
    idea = _idea()
    record = pr.turn_into_version(reg, idea, min_trades=100)
    assert record["version_id"] == "MLH-2 v0.1-x1" and record["label"] == idea.title
    assert record["evidence"]["prediction"] == pr.prediction_text(100) and "100 trades" in pr.prediction_text(100)
    assert record["evidence"]["proposal_key"] == idea.key and "in-sample" in record["reason"]
    assert pr.tested_as(idea, ex.versions(reg)).record["version_id"] == "MLH-2 v0.1-x1"
    with pytest.raises(ValueError, match="already recorded"):
        pr.turn_into_version(reg, idea, min_trades=100)
    # A version created by hand with the same change is recognised as the same idea.
    other = ExperimentRegistry(tmp_path / "other.sqlite")
    ex.create_version(other, "MLH-2", "skip_condition", dict(idea.change), "by hand")
    assert pr.tested_as(idea, ex.versions(other)) is not None


def test_dismissal_needs_a_note_is_permanent_and_can_be_reopened(tmp_path: Path) -> None:
    import sqlite3

    reg = ExperimentRegistry(tmp_path / "db.sqlite")
    idea = _idea()
    with pytest.raises(ValueError, match="note"):
        pr.dismiss(reg, idea, " ")
    pr.dismiss(reg, idea, "looks like noise")
    assert pr.dismissed(idea, reg.list_proposal_events())["note"] == "looks like noise"
    pr.reopen(reg, idea)
    assert pr.dismissed(idea, reg.list_proposal_events()) is None
    assert [e["event"] for e in reg.list_proposal_events()] == ["dismissed", "reopened"]
    conn = sqlite3.connect(reg.db_path, isolation_level=None)
    with pytest.raises(sqlite3.DatabaseError, match="permanent"):
        conn.execute("DELETE FROM proposal_events")
    conn.close()


# --- track record ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("orig_r, exp_r, exp_trades, expected", [
    (0.04, 0.01, 91, False),       # the real MLH-2 v0.1-x1 result: lower R
    (0.04, 0.06, 150, True),       # higher R with enough trades
    (0.04, 0.06, 99, False),       # higher R but too few trades
    (0.04, 0.04, 150, False),      # equal is not better
])
def test_held_up_rule(orig_r, exp_r, exp_trades, expected) -> None:
    original = _group("MLH-2 v0.1", [_run("validation, base costs", {"trades": 193, "expectancy_r": orig_r})])
    candidate = _group("MLH-2 v0.1-x1", [_run("validation, base costs", {"trades": exp_trades, "expectancy_r": exp_r})],
                       gid="g2", verdict="INCONCLUSIVE")
    assert pr.held_up(original, candidate, 100)[0] is expected


def test_held_up_is_unknown_when_not_comparable() -> None:
    original = _group("MLH-2 v0.1", [_run("validation, base costs", {"trades": 193, "expectancy_r": 0.04})])
    other_window = _group("MLH-2 v0.1-x1", [_run("validation, base costs", {"trades": 150, "expectancy_r": 0.09},
                                                 window="2025-01-01..2025-12-31")], gid="g2")
    assert pr.held_up(original, other_window, 100)[0] is None
    assert pr.held_up(original, None, 100)[0] is None
