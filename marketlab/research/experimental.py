"""Experimental strategy versions: a recorded, testable change to an approved strategy.

What this file does
-------------------
An approved strategy (MLH-1, MLH-2, MLH-3) is never changed. An idea for improving it becomes a NEW
version, recorded permanently in the registry (`strategy_versions`) with:
  - what changed (one of two kinds, below),
  - why (the reason, in words),
  - the evidence the idea came from (e.g. a Stage 1 condition result on the development period).

Two kinds of change are possible, both mechanical, so no rule is invented:
  skip_condition  the original strategy's trades, minus those taken in a named market condition
                  (the same conditions as the Insights page, labelled with completed daily bars only)
  parameters      the original rules with different values for existing parameters

`build_strategy()` turns a recorded version into a StrategyUnderTest that the normal validation runs
exactly like the original. It is marked experimental: it is judged against the same fixed criteria,
but it can never reach the final holdout until the owner approves it (an `approved` event).

Honesty notes shown wherever a version's results appear:
  - the development period is IN-SAMPLE for a change found on development data; only the validation
    period is a fair test;
  - every extra version judged on the same validation period raises the chance that one passes by
    luck, so `validation_uses()` counts them.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType
from typing import Any, Mapping, Optional, Sequence

import pandas as pd

from marketlab.research import conditions
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import StrategyUnderTest
from marketlab.signals import TradeProposal
from marketlab.strategies import APPROVED_STRATEGIES

DECISIONS = ("approved", "rejected", "keep_researching")
STATUS_TEXT = {
    "proposed": "Proposed, not tested yet",
    "validated": "Tested, waiting for your decision",
    "approved": "Approved by you",
    "rejected": "Rejected by you",
    "keep_researching": "Keep researching",
}

HOURS = [f"{h:02d}:00" for h in range(24)]
CONDITION_VALUES: dict[str, list[str]] = {
    "trend_alignment": list(conditions.TREND_ORDER),
    "volatility": list(conditions.VOL_ORDER),
    "weekday": list(conditions.WEEKDAYS),
    "entry_hour": HOURS,
}


class ExperimentalVersionError(ValueError):
    """An experimental version can't be created or built as asked."""


def is_experimental(version: str) -> bool:
    return "-x" in str(version)


def bar_minutes(timeframe: str) -> int:
    units = {"M": 1, "H": 60, "D": 1440}
    if not timeframe or timeframe[0] not in units or not timeframe[1:].isdigit():
        raise ExperimentalVersionError(f"unknown timeframe '{timeframe}'")
    return units[timeframe[0]] * int(timeframe[1:])


def condition_warmup_days(feature: str) -> int:
    """Completed days of history a condition label needs before it equals the label on the full data."""
    if feature == "trend_alignment":
        return max(conditions.TREND_DAYS, conditions.ATR_DAYS + 1) + 3
    if feature == "volatility":
        return conditions.ATR_DAYS + 1 + conditions.VOL_LOOKBACK_DAYS + 3
    return 0   # weekday and entry hour are read from the clock


# --- checking a proposed change -----------------------------------------------------------------------------


def change_problems(base_name: str, change_type: str, change: Mapping[str, Any]) -> list[str]:
    """Everything wrong with a proposed change. An empty list means it can be recorded."""
    if base_name not in APPROVED_STRATEGIES:
        return [f"'{base_name}' is not an approved strategy"]
    module = APPROVED_STRATEGIES[base_name]
    problems: list[str] = []
    if change_type == "skip_condition":
        feature = change.get("feature")
        values = list(change.get("conditions") or [])
        if feature not in CONDITION_VALUES:
            problems.append(f"unknown condition '{feature}'; choose one of {', '.join(CONDITION_VALUES)}")
        elif not values:
            problems.append("choose at least one condition to skip")
        else:
            unknown = [v for v in values if v not in CONDITION_VALUES[feature]]
            if unknown:
                problems.append(f"unknown value(s) for {conditions.FEATURES[feature]}: {', '.join(unknown)}")
            if len(set(values)) == len(CONDITION_VALUES[feature]):
                problems.append("skipping every condition would leave no trades")
        extra = set(change) - {"feature", "conditions"}
        if extra:
            problems.append(f"unexpected field(s): {', '.join(sorted(extra))}")
    elif change_type == "parameters":
        params = dict(change.get("params") or {})
        if not params:
            problems.append("give at least one parameter to change")
        unknown = [k for k in params if k not in module.DEFAULT_PARAMS]
        if unknown:
            problems.append(f"{base_name} has no parameter(s) {', '.join(unknown)}")
        same = [k for k, v in params.items() if k in module.DEFAULT_PARAMS and v == module.DEFAULT_PARAMS[k]]
        if same:
            problems.append(f"unchanged value for {', '.join(same)}: a version must change something")
        if not problems:
            try:
                module.strategy_under_test({**module.DEFAULT_PARAMS, **params})
            except Exception as exc:  # the strategy's own parameter checks decide what is allowed
                problems.append(f"{base_name} refuses these values: {exc}")
    else:
        problems.append(f"unknown kind of change '{change_type}'")
    return problems


def describe_change(change_type: str, change: Mapping[str, Any]) -> str:
    if change_type == "skip_condition":
        feature = conditions.FEATURES.get(change.get("feature", ""), change.get("feature", ""))
        values = ", ".join(f"“{v}”" for v in change.get("conditions", []))
        return f"Skip the original's trades when {feature.lower()} is {values}; every other rule unchanged."
    if change_type == "parameters":
        parts = ", ".join(f"{k} = {v}" for k, v in sorted((change.get("params") or {}).items()))
        return f"Same rules with {parts}."
    return "Unknown change"


def default_label(base_name: str, change_type: str, change: Mapping[str, Any]) -> str:
    if change_type == "skip_condition":
        return f"{base_name} without “{'”, “'.join(change.get('conditions', []))}” trades"
    return f"{base_name} with " + ", ".join(f"{k}={v}" for k, v in sorted((change.get("params") or {}).items()))


def create_version(
    registry: ExperimentRegistry,
    base_name: str,
    change_type: str,
    change: Mapping[str, Any],
    reason: str,
    evidence: Optional[Mapping[str, Any]] = None,
    label: str = "",
) -> dict[str, Any]:
    """Check and permanently record a new experimental version of an approved strategy."""
    problems = change_problems(base_name, change_type, change)
    if not reason or not reason.strip():
        problems.append("say why this change is worth testing")
    if problems:
        raise ExperimentalVersionError("; ".join(problems))
    module = APPROVED_STRATEGIES[base_name]
    return registry.record_strategy_version(
        base_name=base_name, base_version=module.VERSION,
        label=label.strip() or default_label(base_name, change_type, change),
        change_type=change_type, change=dict(change), reason=reason, evidence=dict(evidence or {}),
    )


# --- status ----------------------------------------------------------------------------------------------------


def status(events: Sequence[Mapping[str, Any]]) -> str:
    """The latest owner decision, otherwise 'validated' after a test, otherwise 'proposed'."""
    decisions = [e for e in events if e["event"] in DECISIONS]
    if decisions:
        return str(decisions[-1]["event"])
    if any(e["event"] == "validated" for e in events):
        return "validated"
    return "proposed"


def record_decision(registry: ExperimentRegistry, version_id: str, decision: str, note: str) -> int:
    if decision not in DECISIONS:
        raise ExperimentalVersionError(f"decision must be one of {', '.join(DECISIONS)}")
    if not note or not note.strip():
        raise ExperimentalVersionError("write a short note saying why")
    events = registry.list_version_events(version_id)
    if decision == "approved" and not any(e["event"] == "validated" for e in events):
        raise ExperimentalVersionError("a version can only be approved after it has been tested")
    return registry.record_version_event(version_id, decision, note)


# --- building the version for validation -------------------------------------------------------------------------


def label_proposals(proposals: Sequence[TradeProposal], bars: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """The proposals' market conditions at the decision moment (the signal bar's close), as on the Insights page.

    The planned entry is the signal bar's close; the weekday and hour are read from it, because the actual
    fill time (the next bar that exists) is not known when the decision is made.
    """
    if not proposals:
        return pd.DataFrame(columns=["signal_time", "direction", "entry_time", *conditions.FEATURES])
    frame = pd.DataFrame({
        "signal_time": [p.signal_time for p in proposals],
        "direction": [p.direction for p in proposals],
    })
    frame["entry_time"] = pd.to_datetime(frame["signal_time"], utc=True) + pd.Timedelta(minutes=minutes)
    return conditions.label_entry_conditions(frame, bars, bar_minutes=minutes)


def skip_filter(base_generate, feature: str, skipped: Sequence[str], minutes: int):
    skipped = set(skipped)

    def generate(bars: pd.DataFrame, params: Optional[Mapping[str, Any]] = None) -> list[TradeProposal]:
        proposals = list(base_generate(bars, params))
        if not proposals:
            return []
        labels = label_proposals(proposals, bars, minutes)[feature].tolist()
        return [p for p, label in zip(proposals, labels) if label not in skipped]

    return generate


def build_strategy(record: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> StrategyUnderTest:
    """A recorded version, ready for the normal validation. Approved only if the owner approved it."""
    base_name = record["base_name"]
    if base_name not in APPROVED_STRATEGIES:
        raise ExperimentalVersionError(f"'{base_name}' is not an approved strategy")
    module: ModuleType = APPROVED_STRATEGIES[base_name]
    if record["base_version"] != module.VERSION:
        raise ExperimentalVersionError(
            f"{record['version_id']} was built on {base_name} v{record['base_version']}, "
            f"but the approved version is now v{module.VERSION}")
    change_type, change = record["change_type"], record["change"]
    problems = change_problems(base_name, change_type, change)
    if problems:
        raise ExperimentalVersionError("; ".join(problems))
    params = dict(module.DEFAULT_PARAMS)
    if change_type == "parameters":
        params.update(change["params"])
    base = module.strategy_under_test(params)
    generate, warmup = base.generate, base.warmup_bars
    if change_type == "skip_condition":
        minutes = bar_minutes(module.TIMEFRAME)
        generate = skip_filter(base.generate, change["feature"], change["conditions"], minutes)
        bars_per_day = 1440 // minutes
        warmup = max(warmup, int(condition_warmup_days(change["feature"]) * bars_per_day * 1.5))
    definition = {
        "version_id": record["version_id"], "base": f"{base_name} v{record['base_version']}",
        "label": record["label"], "change_type": change_type, "change": change,
        "change_text": describe_change(change_type, change), "reason": record["reason"],
        "evidence": record["evidence"],
    }
    return StrategyUnderTest(
        name=base_name, version=record["version"], generate=generate, params=base.params, warmup_bars=warmup,
        approved=status(events) == "approved", experimental=True, definition=definition,
    )


# --- how often the validation period has been used -------------------------------------------------------------


def validation_uses(records: Sequence[Mapping[str, Any]], strategy_name: str, start: str, end: str) -> list[str]:
    """Distinct versions of a strategy already judged by a completed validation on this exact period."""
    seen: list[str] = []
    for r in records:
        if (r["strategy_name"] == strategy_name and r["status"] == "completed"
                and str(r.get("notes", "")).startswith("M5 validation summary")
                and str(r["date_range_end"]) == str(end) and str(r["date_range_start"]) == str(start)
                and r["strategy_version"] not in seen):
            seen.append(r["strategy_version"])
    return seen


@dataclass
class VersionView:
    """A version with everything the pages show about it."""
    record: dict[str, Any]
    events: list[dict[str, Any]]

    @property
    def status(self) -> str:
        return status(self.events)

    @property
    def status_text(self) -> str:
        return STATUS_TEXT[self.status]

    @property
    def change_text(self) -> str:
        return describe_change(self.record["change_type"], self.record["change"])

    @property
    def validations(self) -> list[str]:
        return [e["experiment_id"] for e in self.events if e["event"] == "validated" and e["experiment_id"]]


def versions(registry: ExperimentRegistry, base_name: Optional[str] = None) -> list[VersionView]:
    events = registry.list_version_events()
    return [VersionView(r, [e for e in events if e["version_id"] == r["version_id"]])
            for r in registry.list_strategy_versions(base_name)]
