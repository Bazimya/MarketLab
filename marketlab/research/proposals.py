"""Research improvement proposals: testable ideas drawn from recorded evidence, with a track record.

What this file does
-------------------
1. Lists every improvement idea the recorded development-period evidence suggests, from two sources:
     market conditions     a condition whose trades averaged below zero and clearly below the rest
                           (Stage 1 labels) -> "skip trades in that condition"
     parameter sensitivity a nearby parameter value from the validation's sensitivity runs that did
                           clearly better than the approved value -> "use that value"
   Each idea is labelled:
     SUPPORTED    the condition is a Stage 1 finding (enough trades, 99% range wholly below zero);
     EXPLORATORY  a lead only (a difference of at least MIN_GAIN_R without that evidence). All parameter
                  ideas are exploratory: the best of several nearby values looks good partly by chance.
2. Fixes, BEFORE any test, what counts as success (PREDICTION): on the validation period at base costs,
   a higher average result per trade than the original, with at least the minimum trade count.
3. Turns an idea into an experimental version (marketlab/research/experimental.py) on the owner's click,
   with the evidence and the prediction stored in the version's permanent record. Nothing is tested or
   created automatically.
4. Keeps a track record: of the ideas tested, how many held up on data they were not found on. That base
   rate is the honest answer to "how much should I trust the next idea?".

All ideas come from development-period runs, so the validation period stays out-of-sample for them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, Mapping, Optional, Sequence

import pandas as pd

from marketlab.research import catalog, conditions, experimental, insights
from marketlab.research.registry import ExperimentRegistry
from marketlab.strategies import APPROVED_STRATEGIES

MIN_GAIN_R = 0.05                    # same gap as a Stage 1 "leaning"
WARMUP_LABELS = {"No trend data yet", "Not enough history"}   # artefacts of too little history, not market states
SUPPORTED, EXPLORATORY = "supported", "exploratory"
HEADLINE_ROLE = "Validation period, base costs"
DEVELOPMENT_ROLE = "Development period, full"


def prediction_text(min_trades: int) -> str:
    return (f"Holds up only if, on the validation period at base costs, its average result per trade (R) is higher "
            f"than the original's and it has at least {min_trades} trades.")


def _canonical(change_type: str, change: Mapping[str, Any]) -> dict[str, Any]:
    if change_type == "skip_condition":
        return {"feature": change.get("feature"), "conditions": sorted(change.get("conditions") or [])}
    return {"params": dict(sorted((change.get("params") or {}).items()))}


def proposal_key(base_name: str, base_version: str, change_type: str, change: Mapping[str, Any]) -> str:
    """The same change to the same strategy version always gets the same key."""
    text = json.dumps([base_name, base_version, change_type, _canonical(change_type, change)], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


@dataclass
class Idea:
    key: str
    base_name: str
    base_version: str
    change_type: str
    change: dict[str, Any]
    title: str
    hypothesis: str
    strength: str
    source: str
    evidence: dict[str, Any]
    before: dict[str, Any]           # development period, the original: trades and average R
    after: dict[str, Any]            # development period, with the change (in-sample, flatters the idea)
    notes: list[str] = field(default_factory=list)

    @property
    def gain_r(self) -> float:
        return float(self.after["mean_r"]) - float(self.before["mean_r"])


def _module(base_name: str) -> ModuleType:
    if base_name not in APPROVED_STRATEGIES:
        raise ValueError(f"'{base_name}' is not an approved strategy")
    return APPROVED_STRATEGIES[base_name]


def _num(x: Any) -> Optional[float]:
    """A number, or None for a missing value (pandas turns None into NaN inside tables)."""
    return None if x is None or pd.isna(x) else float(x)


def _r(x: Any) -> Optional[float]:
    value = _num(x)
    return None if value is None else round(value, 4)


# --- source 1: market conditions --------------------------------------------------------------------------------------


def condition_ideas(base_name: str, labelled: pd.DataFrame, group: catalog.ExperimentGroup,
                    min_trades: int = conditions.MIN_TRADES) -> list[Idea]:
    """'Skip trades in this condition' ideas from the development run's labelled trades."""
    module = _module(base_name)
    if labelled is None or labelled.empty:
        return []
    dev = insights.run_by_role(group, DEVELOPMENT_ROLE)
    label = f"{base_name} v{module.VERSION}"
    supported = {(f.feature, f.condition) for f in conditions.findings(labelled, label, min_trades)
                 if f.kind == "weakness"}
    everything = conditions._stats(labelled)
    ideas = []
    for feature, feature_name in conditions.FEATURES.items():
        if labelled[feature].nunique() < 2:
            continue
        for row in conditions.condition_table(labelled, feature).itertuples(index=False):
            mean_r = _num(row.mean_r)
            if row.condition in WARMUP_LABELS or row.trades < min_trades or mean_r is None or mean_r >= 0:
                continue
            kept = labelled[labelled[feature] != row.condition]
            rest = conditions._stats(kept)
            if rest["trades"] < min_trades or rest["mean_r"] is None:
                continue
            is_supported = (feature, row.condition) in supported
            if not is_supported and rest["mean_r"] - mean_r < MIN_GAIN_R:
                continue
            change = {"feature": feature, "conditions": [row.condition]}
            strength = SUPPORTED if is_supported else EXPLORATORY
            ideas.append(Idea(
                key=proposal_key(base_name, module.VERSION, "skip_condition", change),
                base_name=base_name, base_version=module.VERSION, change_type="skip_condition", change=change,
                title=f"{base_name} without “{row.condition}” trades",
                hypothesis=(f"{base_name} does better if it skips trades when {feature_name.lower()} is "
                            f"“{row.condition}”."),
                strength=strength, source="Market conditions",
                evidence={
                    "source": f"market conditions on the development period (in-sample), {label} validation "
                              f"{group.group_id}, development run {dev['experiment_id'] if dev else 'unknown'}",
                    "condition": f"{feature_name}: {row.condition}",
                    "condition_trades": int(row.trades), "condition_average_r": _r(mean_r),
                    "condition_average_r_95_range": f"{row.ci_low:+.3f} to {row.ci_high:+.3f}"
                    if _num(row.ci_low) is not None and _num(row.ci_high) is not None else "not available",
                    "condition_profit_factor": _r(row.profit_factor),
                    "other_trades": int(rest["trades"]), "other_average_r": _r(rest["mean_r"]),
                    "strength": "finding (99% range wholly below zero)" if is_supported
                    else "lead only, not a finding",
                },
                before={"trades": int(everything["trades"]), "mean_r": float(everything["mean_r"])},
                after={"trades": int(rest["trades"]), "mean_r": float(rest["mean_r"])},
            ))
    return ideas


# --- source 2: parameter sensitivity ------------------------------------------------------------------------------------


def _sensitivity_value(module: ModuleType, record: Mapping[str, Any]) -> Optional[tuple[str, Any]]:
    """Which grid value a sensitivity run used, matched against the strategy's own grid (never parsed)."""
    role = catalog.role(record)
    if not role.startswith("Sensitivity: "):
        return None
    text = role[len("Sensitivity: "):]
    for name, values in module.SENSITIVITY_GRID.items():
        for value in values:
            if text == f"{name}={value}":
                return name, value
    return None


def parameter_ideas(base_name: str, group: catalog.ExperimentGroup,
                    min_trades: int = conditions.MIN_TRADES) -> list[Idea]:
    """'Use this nearby value' ideas: sensitivity runs (development period) clearly better than the approved value."""
    module = _module(base_name)
    dev = insights.run_by_role(group, DEVELOPMENT_ROLE)
    base_metrics = (dev or {}).get("metrics") or {}
    base_r = base_metrics.get("expectancy_r")
    if base_r is None:
        return []
    runs = [(m, _sensitivity_value(module, m)) for m in group.members]
    runs = [(m, nv) for m, nv in runs if nv is not None]
    ideas = []
    for record, (name, value) in runs:
        metrics = record.get("metrics") or {}
        r, trades = metrics.get("expectancy_r"), int(metrics.get("trades") or 0)
        if r is None or trades < min_trades or r - base_r < MIN_GAIN_R or value == module.DEFAULT_PARAMS.get(name):
            continue
        change = {"params": {name: value}}
        tried = len(module.SENSITIVITY_GRID.get(name, []))
        ideas.append(Idea(
            key=proposal_key(base_name, module.VERSION, "parameters", change),
            base_name=base_name, base_version=module.VERSION, change_type="parameters", change=change,
            title=f"{base_name} with {name} = {value}",
            hypothesis=f"{base_name} does better with {name} = {value} instead of {module.DEFAULT_PARAMS[name]}.",
            strength=EXPLORATORY, source="Parameter sensitivity",
            evidence={
                "source": f"parameter sensitivity on the development period (in-sample), {base_name} "
                          f"v{module.VERSION} validation {group.group_id}, run {record['experiment_id']}",
                "approved_value": module.DEFAULT_PARAMS[name], "approved_trades": int(base_metrics.get("trades") or 0),
                "approved_average_r": _r(base_r), "new_value": value, "new_trades": trades, "new_average_r": _r(r),
                "values_tried_for_this_parameter": tried,
                "strength": "lead only: the best of several nearby values looks good partly by chance",
            },
            before={"trades": int(base_metrics.get("trades") or 0), "mean_r": float(base_r)},
            after={"trades": trades, "mean_r": float(r)},
            notes=[f"{tried} values of {name} were tried; picking the best of several makes it look better than it is."],
        ))
    return ideas


def rank(ideas: Sequence[Idea]) -> list[Idea]:
    """Supported ideas first, then by the in-sample gain per trade (largest first). One entry per key."""
    unique: dict[str, Idea] = {}
    for idea in ideas:
        unique.setdefault(idea.key, idea)
    return sorted(unique.values(), key=lambda i: (i.strength != SUPPORTED, -i.gain_r))


def still_losing(idea: Idea) -> bool:
    """Even on the data it was found on, the changed strategy would still lose on average."""
    return float(idea.after["mean_r"]) <= 0


# --- status, decisions and turning an idea into a version ----------------------------------------------------------------


def version_key(record: Mapping[str, Any]) -> str:
    return proposal_key(record["base_name"], record["base_version"], record["change_type"], record["change"])


def tested_as(idea: Idea, versions: Sequence[experimental.VersionView]) -> Optional[experimental.VersionView]:
    return next((v for v in versions if version_key(v.record) == idea.key), None)


def dismissed(idea: Idea, events: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The dismissal in force for this idea, if its latest event is a dismissal."""
    mine = [e for e in events if e["proposal_key"] == idea.key]
    return mine[-1] if mine and mine[-1]["event"] == "dismissed" else None


def dismiss(registry: ExperimentRegistry, idea: Idea, note: str) -> int:
    if not note or not note.strip():
        raise ValueError("write a short note saying why")
    return registry.record_proposal_event(idea.key, idea.base_name, "dismissed", note)


def reopen(registry: ExperimentRegistry, idea: Idea, note: str = "reopened") -> int:
    return registry.record_proposal_event(idea.key, idea.base_name, "reopened", note or "reopened")


def turn_into_version(registry: ExperimentRegistry, idea: Idea, min_trades: int) -> dict[str, Any]:
    """Record the idea as an experimental version, with its evidence and the success rule fixed now."""
    existing = [v for v in registry.list_strategy_versions(idea.base_name) if version_key(v) == idea.key]
    if existing:
        raise ValueError(f"this idea was already recorded as {existing[0]['version_id']}")
    reason = (f"{idea.hypothesis} Evidence ({idea.strength}): on the development period the original averaged "
              f"{idea.before['mean_r']:+.3f} R over {idea.before['trades']} trades; with the change it would have "
              f"averaged {idea.after['mean_r']:+.3f} R over {idea.after['trades']} trades (in-sample).")
    evidence = {**idea.evidence, "proposal_key": idea.key, "proposal_strength": idea.strength,
                "prediction": prediction_text(min_trades)}
    return experimental.create_version(registry, idea.base_name, idea.change_type, idea.change, reason, evidence,
                                       label=idea.title)


# --- track record -----------------------------------------------------------------------------------------------------------


@dataclass
class TrackRow:
    version_id: str
    label: str
    status: str
    original_r: Optional[float]
    experimental_r: Optional[float]
    experimental_trades: Optional[int]
    held_up: Optional[bool]          # None: not tested yet, or nothing comparable to judge it against


def held_up(original: Optional[catalog.ExperimentGroup], candidate: Optional[catalog.ExperimentGroup],
            min_trades: int) -> tuple[Optional[bool], Optional[float], Optional[float], Optional[int]]:
    """The fixed success rule (prediction_text): judged on the validation period at base costs only."""
    if original is None or candidate is None or insights.comparison_problems(original, candidate):
        return None, None, None, None
    a = (insights.run_by_role(original, HEADLINE_ROLE) or {}).get("metrics") or {}
    b = (insights.run_by_role(candidate, HEADLINE_ROLE) or {}).get("metrics") or {}
    ra, rb, trades = a.get("expectancy_r"), b.get("expectancy_r"), b.get("trades")
    if ra is None or rb is None or trades is None:
        return None, ra, rb, trades
    return bool(rb > ra and int(trades) >= min_trades), ra, rb, int(trades)


def track_record(versions: Sequence[experimental.VersionView], groups: Sequence[catalog.ExperimentGroup],
                 min_trades: int) -> list[TrackRow]:
    rows = []
    for v in versions:
        rec = v.record
        candidate = insights.latest_validation(list(groups), rec["version_id"])
        original = insights.latest_validation(list(groups), f"{rec['base_name']} v{rec['base_version']}")
        result, ra, rb, trades = held_up(original, candidate, min_trades)
        rows.append(TrackRow(rec["version_id"], rec["label"], v.status_text, ra, rb, trades, result))
    return rows
