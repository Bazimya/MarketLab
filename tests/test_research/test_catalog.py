"""Experiment catalog: rows grouped into the experiments a person thinks in, named in plain words."""

from __future__ import annotations

from marketlab.research import catalog


def _row(eid: str, notes: str, created: str = "2026-12-23T19:10:29+00:00", verdict=None, metrics=None,
         strategy: str = "MLH-2", dataset: str = "XAUUSD_M15_x") -> dict:
    return {"experiment_id": eid, "notes": notes, "created_at": created, "verdict": verdict, "status": "completed",
            "strategy_name": strategy, "strategy_version": "0.1", "dataset_id": dataset, "timeframes": ["M15"],
            "date_range_start": "2025-02-19", "date_range_end": "2026-02-16", "metrics": metrics or {}}


SUMMARY = "aaa111"
RECORDS = [
    _row(SUMMARY, "M5 validation summary", verdict="PASS",
         metrics={"headline": {"trades": 193, "profit_factor": 1.25}, "reasons": ["all fixed criteria met"]}),
    _row("bbb", f"M5 walk-forward fold 1/4 (validation summary {SUMMARY})"),
    _row("ccc", f"M5 validation, base costs (validation summary {SUMMARY})",
         metrics={"trades": 193, "data_info": {"evaluated_window": "2025-04-10..2026-02-16"}}),
    _row("ddd", f"M5 validation, zero-cost comparison (validation summary {SUMMARY})"),
    _row("eee", f"M5 parameter trend_days=10 (validation summary {SUMMARY})"),
    _row("fff", 'Backtest "double spread"', created="2026-12-24T08:00:00+00:00", strategy="MLH-3",
         metrics={"trades": 70, "net_profit": -12.5}),
    _row("ggg", "M5 walk-forward fold 1/4 (validation summary missing-summary)", created="2026-12-20T00:00:00+00:00"),
]


def test_roles_are_plain_words() -> None:
    roles = [catalog.role(r) for r in RECORDS]
    assert roles == ["Validation summary", "Walk-forward fold 1/4", "Validation period, base costs",
                     "Validation period, zero-cost comparison", "Sensitivity: trend_days=10",
                     'Backtest "double spread"', "Walk-forward fold 1/4"]


def test_one_validation_with_its_runs_is_one_experiment() -> None:
    groups = catalog.group_experiments(RECORDS)
    assert [g.kind for g in groups] == ["Backtest", "Validation", "Backtest"]   # newest first
    validation = groups[1]
    assert validation.group_id == SUMMARY and len(validation.members) == 4
    assert validation.headline["experiment_id"] == "ccc"                      # base-cost validation run
    assert validation.headline_metrics == {"trades": 193, "profit_factor": 1.25}
    assert validation.name.startswith("MLH-2 v0.1 · Validation · 23 Dec 2026")
    backtest = groups[0]
    assert backtest.headline is backtest.summary and backtest.headline_metrics["net_profit"] == -12.5
    assert backtest.name.startswith('MLH-3 v0.1 · Backtest "double spread"')
    orphan = groups[2]                                       # its summary is missing: shown on its own, not lost
    assert orphan.group_id == "ggg"


def test_every_row_belongs_to_exactly_one_group() -> None:
    groups = catalog.group_experiments(RECORDS)
    seen = [g.group_id for g in groups] + [m["experiment_id"] for g in groups for m in g.members]
    assert sorted(seen) == sorted(r["experiment_id"] for r in RECORDS)
    assert catalog.find_group(groups, "eee").group_id == SUMMARY


def test_zero_cost_is_marked_comparison_only_and_window_is_read() -> None:
    assert catalog.is_comparison_only(RECORDS[3]) and not catalog.is_comparison_only(RECORDS[2])
    assert catalog.evaluated_window(RECORDS[2]) == "2025-04-10 to 2026-02-16"
    assert catalog.evaluated_window(RECORDS[1]) is None          # older rows: only the data span is known


def test_comparison_warns_about_different_datasets() -> None:
    groups = catalog.group_experiments(RECORDS)
    assert catalog.comparison_problems(groups[:1]) == ["choose at least two experiments"]
    assert catalog.comparison_problems([groups[0], groups[1]]) == []
    other = catalog.group_experiments([_row("zzz", "Backtest", dataset="XAUUSD_M15_other")])
    assert any("different datasets" in p for p in catalog.comparison_problems([groups[0], other[0]]))
    rows = catalog.comparison_rows([groups[0], groups[1]])
    assert rows[1]["verdict"] == "PASS" and rows[0]["verdict"] == "no verdict"


def test_failed_note_does_not_break_the_role() -> None:
    failed = _row("x", f"M5 validation, base costs (validation summary {SUMMARY})\nFAILED: ValueError('boom')")
    assert catalog.role(failed) == "Validation period, base costs"
