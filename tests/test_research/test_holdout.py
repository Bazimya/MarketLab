"""Tests for holdout protection (CLAUDE.md Rule 8): unauthorised access must be refused."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from marketlab.config import Period, ResearchPeriods
from marketlab.research.holdout import (
    FINAL_HOLDOUT_CONFIRMATION,
    HoldoutAccessError,
    HoldoutGrant,
    HoldoutNotConfiguredError,
    ensure_outside_holdout,
    mark_holdout_contaminated,
    open_final_holdout,
    verify_grant,
)
from marketlab.research.registry import ExperimentRegistry

HOLDOUT = Period(start=date(2024, 1, 1), end=date(2024, 12, 31))
PERIODS = ResearchPeriods(
    development=Period(start=date(2020, 1, 1), end=date(2022, 12, 31)),
    validation=Period(start=date(2023, 1, 1), end=date(2023, 12, 31)),
    holdout=HOLDOUT,
)


@pytest.fixture
def registry(tmp_path: Path) -> ExperimentRegistry:
    return ExperimentRegistry(tmp_path / "test.sqlite")


# --- ordinary research access ---------------------------------------------------------


def test_no_holdout_defined_blocks_research() -> None:
    with pytest.raises(HoldoutNotConfiguredError):
        ensure_outside_holdout(date(2020, 1, 1), date(2020, 6, 30), ResearchPeriods())


def test_range_before_holdout_is_allowed() -> None:
    ensure_outside_holdout(date(2020, 1, 1), date(2023, 12, 31), PERIODS)  # last day before holdout


def test_range_after_holdout_is_allowed() -> None:
    ensure_outside_holdout(date(2025, 1, 1), date(2025, 3, 1), PERIODS)


@pytest.mark.parametrize(
    "start, end",
    [
        (date(2023, 6, 1), date(2024, 1, 1)),    # touches only the first holdout day
        (date(2024, 3, 1), date(2024, 4, 1)),    # fully inside
        (date(2024, 12, 31), date(2025, 2, 1)),  # touches only the last holdout day
        (date(2020, 1, 1), date(2025, 1, 1)),    # spans the whole holdout
    ],
)
def test_any_overlap_with_holdout_is_refused(start: date, end: date) -> None:
    with pytest.raises(HoldoutAccessError, match="overlaps the final holdout"):
        ensure_outside_holdout(start, end, PERIODS)


def test_utc_datetimes_are_converted_to_utc_days() -> None:
    # 2023-12-31 23:30 in New York is already 2024-01-01 in UTC, so it is inside the holdout.
    new_york = timezone(timedelta(hours=-5))
    late_evening = datetime(2023, 12, 31, 23, 30, tzinfo=new_york)
    with pytest.raises(HoldoutAccessError):
        ensure_outside_holdout(datetime(2023, 12, 1, tzinfo=timezone.utc), late_evening, PERIODS)


def test_naive_datetime_is_refused() -> None:
    with pytest.raises(ValueError, match="no timezone"):
        ensure_outside_holdout(datetime(2020, 1, 1), datetime(2020, 2, 1), PERIODS)


def test_reversed_range_is_refused() -> None:
    with pytest.raises(ValueError):
        ensure_outside_holdout(date(2020, 2, 1), date(2020, 1, 1), PERIODS)


# --- the dedicated final-evaluation route ---------------------------------------------


def test_final_access_needs_exact_confirmation(registry: ExperimentRegistry) -> None:
    with pytest.raises(HoldoutAccessError, match="confirmation"):
        open_final_holdout(PERIODS, registry, "final test", confirmation="yes")
    assert registry.list_holdout_events() == []


def test_final_access_is_recorded(registry: ExperimentRegistry) -> None:
    grant = open_final_holdout(PERIODS, registry, "final evaluation", FINAL_HOLDOUT_CONFIRMATION)
    assert grant.period == HOLDOUT
    events = registry.list_holdout_events()
    assert [(e["event_type"], e["holdout_start"]) for e in events] == [("accessed", "2024-01-01")]
    assert grant.event_id == events[0]["event_id"]
    verify_grant(grant, registry)  # a genuine grant verifies


def test_forged_or_contaminated_grant_is_refused(registry: ExperimentRegistry) -> None:
    with pytest.raises(HoldoutAccessError, match="doesn't match"):
        verify_grant(HoldoutGrant(period=HOLDOUT, event_id=999), registry)
    grant = open_final_holdout(PERIODS, registry, "final evaluation", FINAL_HOLDOUT_CONFIRMATION)
    mark_holdout_contaminated(PERIODS, registry, "strategy changed after viewing holdout")
    with pytest.raises(HoldoutAccessError, match="contaminated"):
        verify_grant(grant, registry)


def test_contaminated_holdout_cannot_be_used_again(registry: ExperimentRegistry) -> None:
    mark_holdout_contaminated(PERIODS, registry, "strategy changed after viewing holdout")
    with pytest.raises(HoldoutAccessError, match="contaminated"):
        open_final_holdout(PERIODS, registry, "second try", FINAL_HOLDOUT_CONFIRMATION)


def test_a_new_independent_holdout_can_be_used_after_contamination(registry: ExperimentRegistry) -> None:
    mark_holdout_contaminated(PERIODS, registry, "strategy changed after viewing holdout")
    new_periods = PERIODS.model_copy(update={"holdout": Period(start=date(2025, 1, 1), end=date(2025, 12, 31))})
    assert open_final_holdout(new_periods, registry, "fresh holdout", FINAL_HOLDOUT_CONFIRMATION).period.start == date(2025, 1, 1)
