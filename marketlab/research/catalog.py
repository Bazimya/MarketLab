"""Readable descriptions of recorded experiments (names, groups, comparisons). Nothing is recalculated.

Why this exists
---------------
One full validation writes MANY experiment rows on purpose: a summary row with the verdict, plus one
row for every run it is made of (walk-forward folds, the full development period, the validation
period under each cost scenario, and the parameter-sensitivity runs). Each run is a real, separate
backtest, recorded on its own so nothing can be hidden. Listed flat they look like duplicates.

This module groups those rows into the research experiments a person thinks in ("MLH-2 validation,
23 Dec"), names every row in plain words, and finds the run whose numbers are the headline. It only
reads what the registry stored; the ids stay available for traceability.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

KIND_VALIDATION = "Validation"
KIND_HOLDOUT = "Final holdout"
KIND_BACKTEST = "Backtest"
KIND_OUT_OF_SAMPLE = "Out-of-sample check"
KIND_AUTOMATED = "Automated research"

HEADLINE_METRICS = ("trades", "net_profit", "profit_factor", "expectancy_r", "win_rate", "max_drawdown_percent")

_PARENT = re.compile(r"\(validation summary ([^)]+)\)")
_QUOTED = re.compile(r'^Backtest "(.*)"$', re.S)


def parent_id(record: dict[str, Any]) -> Optional[str]:
    """For a run that belongs to a validation, the id of its summary row."""
    match = _PARENT.search(record.get("notes") or "")
    return match.group(1) if match else None


def role(record: dict[str, Any]) -> str:
    """What one row is, in plain words, from the notes the research module writes."""
    notes = (record.get("notes") or "").split("\nFAILED:")[0].strip()
    low = notes.lower()
    if low.startswith("m5 validation summary"):
        return "Validation summary"
    if "final holdout evaluation" in low:
        return "Final holdout summary"
    if low.startswith("out-of-sample check summary"):
        return "Out-of-sample check summary"
    if low.startswith("automated research summary"):
        return "Automated research summary"
    if low.startswith("backtest"):
        match = _QUOTED.match(notes)
        return f'Backtest "{match.group(1)}"' if match else "Backtest"
    text = _PARENT.sub("", notes).strip()
    text = re.sub(r"^M5 ", "", text)
    pretty = {
        "development (full)": "Development period, full",
        "validation, base costs": "Validation period, base costs",
        "final holdout, base costs": "Final holdout period, base costs",
        "out-of-sample, base costs": "Out-of-sample period, base costs",
    }
    if text in pretty:
        return pretty[text]
    if text.startswith("walk-forward fold"):
        return "Walk-forward " + text[len("walk-forward "):]
    if text.startswith("Automated research "):
        return text[len("Automated research "):].capitalize()
    if text.startswith("out-of-sample, "):
        return "Out-of-sample period, " + text[len("out-of-sample, "):]
    if text.startswith("validation, "):
        return "Validation period, " + text[len("validation, "):]
    if text.startswith("parameter "):
        return "Sensitivity: " + text[len("parameter "):]
    return text or "Backtest"


def is_headline_run(record: dict[str, Any]) -> bool:
    return role(record) in {"Validation period, base costs", "Final holdout period, base costs",
                            "Out-of-sample period, base costs"}


def is_comparison_only(record: dict[str, Any]) -> bool:
    return "zero-cost" in role(record).lower()


def evaluated_window(record: dict[str, Any]) -> Optional[str]:
    """The tested period without warm-up bars, when it was recorded (runs from 2026-12-24 on)."""
    info = (record.get("metrics") or {}).get("data_info") or {}
    window = info.get("evaluated_window")
    return window.replace("..", " to ") if window else None


def data_span(record: dict[str, Any]) -> str:
    return f"{record['date_range_start']} to {record['date_range_end']}"


def _when(record: dict[str, Any]) -> str:
    try:
        return datetime.fromisoformat(record["created_at"]).strftime("%d %b %Y %H:%M")
    except (KeyError, ValueError):
        return record.get("created_at", "")


@dataclass
class ExperimentGroup:
    """One research experiment as a person thinks of it: a validation, a final holdout or a backtest."""

    group_id: str                    # the summary row's id (or the backtest's own id)
    kind: str
    name: str
    created_at: str
    strategy: str
    dataset_id: str
    status: str
    verdict: Optional[str]
    period: str
    summary: dict[str, Any]
    members: list[dict[str, Any]] = field(default_factory=list)
    headline: Optional[dict[str, Any]] = None   # the row whose trades are the headline result

    @property
    def headline_metrics(self) -> dict[str, Any]:
        metrics = self.summary.get("metrics") or {}
        if "headline" in metrics:
            return metrics["headline"]
        return {k: metrics.get(k) for k in HEADLINE_METRICS}


def group_experiments(records: list[dict[str, Any]]) -> list[ExperimentGroup]:
    """Group rows into experiments, newest first. A run whose summary is missing is shown on its own."""
    by_id = {r["experiment_id"]: r for r in records}
    children: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        pid = parent_id(record)
        if pid and pid in by_id:
            children.setdefault(pid, []).append(record)
    groups: list[ExperimentGroup] = []
    for record in records:
        pid = parent_id(record)
        if pid and pid in by_id:
            continue
        r = role(record)
        if r == "Validation summary":
            kind = KIND_VALIDATION
        elif r == "Final holdout summary":
            kind = KIND_HOLDOUT
        elif r == "Out-of-sample check summary":
            kind = KIND_OUT_OF_SAMPLE
        elif r == "Automated research summary":
            kind = KIND_AUTOMATED
        else:
            kind = KIND_BACKTEST
        strategy = f"{record['strategy_name']} v{record['strategy_version']}"
        members = sorted(children.get(record["experiment_id"], []), key=lambda m: (m["created_at"], m.get("rowid", 0)))
        label = r if kind == KIND_BACKTEST else kind
        group = ExperimentGroup(
            group_id=record["experiment_id"], kind=kind, name=f"{strategy} · {label} · {_when(record)}",
            created_at=record["created_at"], strategy=strategy, dataset_id=record["dataset_id"],
            status=record["status"], verdict=record.get("verdict"),
            period=evaluated_window(record) or data_span(record), summary=record, members=members,
        )
        group.headline = next((m for m in members if is_headline_run(m)), None) if members else (
            record if kind == KIND_BACKTEST else None)
        groups.append(group)
    groups.sort(key=lambda g: g.created_at, reverse=True)
    return groups


def find_group(groups: list[ExperimentGroup], experiment_id: str) -> Optional[ExperimentGroup]:
    """The group an id belongs to (as its summary or as one of its runs)."""
    for group in groups:
        if group.group_id == experiment_id or any(m["experiment_id"] == experiment_id for m in group.members):
            return group
    return None


def comparison_problems(groups: list[ExperimentGroup]) -> list[str]:
    """Why these experiments should not be compared side by side. Empty = comparable."""
    if len(groups) < 2:
        return ["choose at least two experiments"]
    problems = []
    timeframes = {tuple(g.summary.get("timeframes") or []) for g in groups}
    if len(timeframes) > 1:
        problems.append("they use different bar timeframes")
    datasets = {g.dataset_id for g in groups}
    if len(datasets) > 1:
        problems.append("they use different datasets, so differences may come from the data, not the strategy")
    return problems


def comparison_rows(groups: list[ExperimentGroup]) -> list[dict[str, Any]]:
    rows = []
    for g in groups:
        metrics = g.headline_metrics
        rows.append({"experiment": g.name, "kind": g.kind, "strategy": g.strategy, "period": g.period,
                     "verdict": g.verdict or "no verdict", **{k: metrics.get(k) for k in HEADLINE_METRICS}})
    return rows
