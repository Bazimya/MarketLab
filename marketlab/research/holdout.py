"""Holdout protection: keeps the final test period away from ordinary research (CLAUDE.md Rule 8).

What this file does
-------------------
The final holdout is a slice of history kept unseen until the very end, so the
strategy's final test uses data it was never tuned on. Two rules are enforced:

1. `ensure_outside_holdout(start, end, periods)` must be called by every ordinary
   research function before it loads data. It raises an error if the requested
   dates touch the holdout, or if no holdout has been defined yet. Without a defined
   holdout, any data used now could silently become "final test" data later.

2. `open_final_holdout(...)` is the ONLY way to get the holdout dates. It needs an
   exact confirmation sentence, records the access in the experiment registry, and
   refuses a holdout that was previously marked contaminated (used to change the strategy).

All dates are UTC calendar days. A datetime without a timezone is refused, because
we can't know which day it means.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from marketlab.config import Period, ResearchPeriods
from marketlab.research.registry import ExperimentRegistry

FINAL_HOLDOUT_CONFIRMATION = "I am running the final holdout evaluation"


class HoldoutAccessError(Exception):
    """Research tried to use the final holdout period without authorisation."""


class HoldoutNotConfiguredError(HoldoutAccessError):
    """No holdout period is defined in config/research.yaml yet."""


def _as_utc_date(value: date) -> date:
    """Turn a date or a timezone-aware datetime into a UTC calendar date."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("datetime has no timezone; MarketLab uses timezone-aware UTC datetimes")
        return value.astimezone(timezone.utc).date()
    return value


def _require_holdout(periods: ResearchPeriods) -> Period:
    if not periods.holdout.is_set():
        raise HoldoutNotConfiguredError(
            "no final holdout is defined in config/research.yaml (periods.holdout). "
            "Define it before loading research data."
        )
    return periods.holdout


def ensure_outside_holdout(start: date, end: date, periods: ResearchPeriods) -> None:
    """Raise HoldoutAccessError unless [start, end] lies completely outside the holdout."""
    start_day, end_day = _as_utc_date(start), _as_utc_date(end)
    if start_day > end_day:
        raise ValueError(f"start {start_day} is after end {end_day}")
    holdout = _require_holdout(periods)
    if holdout.overlaps(start_day, end_day):
        raise HoldoutAccessError(
            f"requested {start_day}..{end_day} overlaps the final holdout "
            f"{holdout.start}..{holdout.end}. Ordinary research may not use it."
        )


@dataclass(frozen=True)
class HoldoutGrant:
    """Proof that the final holdout was opened through open_final_holdout (and recorded)."""

    period: Period
    event_id: int


def verify_grant(grant: HoldoutGrant, registry: ExperimentRegistry) -> None:
    """Check that a grant matches a recorded 'accessed' event and the holdout isn't contaminated."""
    events = {e["event_id"]: e for e in registry.list_holdout_events()}
    event = events.get(grant.event_id)
    if (
        event is None
        or event["event_type"] != "accessed"
        or event["holdout_start"] != grant.period.start.isoformat()  # type: ignore[union-attr]
        or event["holdout_end"] != grant.period.end.isoformat()  # type: ignore[union-attr]
    ):
        raise HoldoutAccessError("holdout grant doesn't match any recorded final-holdout access")
    if registry.holdout_contaminated(grant.period.start, grant.period.end):  # type: ignore[arg-type]
        raise HoldoutAccessError("this holdout was marked contaminated; its grant is no longer valid")


def open_final_holdout(
    periods: ResearchPeriods, registry: ExperimentRegistry, reason: str, confirmation: str
) -> HoldoutGrant:
    """The dedicated final-evaluation entry point. Returns a recorded HoldoutGrant if allowed."""
    holdout = _require_holdout(periods)
    if confirmation != FINAL_HOLDOUT_CONFIRMATION:
        raise HoldoutAccessError(
            "final holdout access needs the exact confirmation sentence "
            f"'{FINAL_HOLDOUT_CONFIRMATION}'"
        )
    if not reason.strip():
        raise HoldoutAccessError("a reason for the final evaluation must be given")
    if registry.holdout_contaminated(holdout.start, holdout.end):  # type: ignore[arg-type]
        raise HoldoutAccessError(
            f"holdout {holdout.start}..{holdout.end} was marked contaminated. "
            "Define a new, independent holdout period for a final evaluation."
        )
    event_id = registry.record_holdout_event("accessed", holdout.start, holdout.end, reason)  # type: ignore[arg-type]
    return HoldoutGrant(period=holdout, event_id=event_id)


def mark_holdout_contaminated(periods: ResearchPeriods, registry: ExperimentRegistry, reason: str) -> None:
    """Record that the holdout was seen and used to change the strategy. This is permanent."""
    holdout = _require_holdout(periods)
    registry.record_holdout_event("contaminated", holdout.start, holdout.end, reason)  # type: ignore[arg-type]
