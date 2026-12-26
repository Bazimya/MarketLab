"""Tests for marketlab/config.py: loading, validation and missing-value reporting."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from marketlab.config import ConfigError, InstrumentSpec, config_hash, find_missing, load_config
from tests.conftest import TEST_ONLY_COMPLETE_INSTRUMENT, edit_yaml


# --- the real project configuration -------------------------------------------------


def test_project_config_loads(config_dir: Path) -> None:
    config = load_config(config_dir)
    assert "XAUUSD" in config.instruments.instruments


def test_unknown_broker_values_are_reported_as_missing(config_dir: Path) -> None:
    def blank(d):
        x = d["instruments"]["XAUUSD"]
        x["contract_size"] = x["tick_value"] = None
        x["swap"]["long"] = None
        x["commission"]["type"] = None
        x["spread"]["model"] = None
    edit_yaml(config_dir / "instruments.yaml", blank)
    missing = load_config(config_dir).missing_report()["instruments.yaml"]
    # Unknown values must be reported, never defaulted.
    for path in ("contract_size", "tick_value", "swap.long", "commission.type", "spread.model"):
        assert f"instruments.XAUUSD.{path}" in missing


def test_project_config_matches_the_recorded_decisions(config_dir: Path) -> None:
    """Owner decisions 2026-12-23 (docs/DECISIONS.md): criteria fixed, periods set from the data."""
    config = load_config(config_dir)
    periods = config.research.periods
    assert [(str(p.start), str(p.end)) for p in (periods.development, periods.validation, periods.holdout)] == [
        ("2022-09-19", "2025-04-09"), ("2025-04-10", "2026-02-16"), ("2026-12-23", "2027-06-30")]   # holdout replaced 2026-12-23
    assert config.sessions.broker_server_timezone == "Europe/Athens"
    criteria = config.research.acceptance_criteria
    assert criteria.status == "fixed" and str(criteria.fixed_on) == "2026-12-23"
    assert (criteria.min_trades, criteria.min_profit_factor, criteria.min_expectancy_r,
            criteria.max_drawdown_percent) == (100, 1.2, 0.01, 25.0)
    assert (config.research.account.starting_balance, config.research.account.risk_per_trade_percent) == (10000, 1.0)


# --- file-level errors --------------------------------------------------------------


def test_missing_file_is_a_config_error(config_dir: Path) -> None:
    (config_dir / "sessions.yaml").unlink()
    with pytest.raises(ConfigError, match="not found"):
        load_config(config_dir)


def test_typo_in_key_is_rejected(config_dir: Path) -> None:
    edit_yaml(config_dir / "instruments.yaml", lambda d: d["instruments"]["XAUUSD"].update({"tick_sise": 0.01}))
    with pytest.raises(ConfigError, match="tick_sise"):
        load_config(config_dir)


# --- instruments ----------------------------------------------------------------------


def test_negative_tick_size_is_rejected(config_dir: Path) -> None:
    edit_yaml(config_dir / "instruments.yaml", lambda d: d["instruments"]["XAUUSD"].update({"tick_size": -0.01}))
    with pytest.raises(ConfigError, match="tick_size"):
        load_config(config_dir)


def test_min_lot_larger_than_max_lot_is_rejected(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "instruments.yaml",
        lambda d: d["instruments"]["XAUUSD"].update({"min_lot": 5.0, "max_lot": 1.0}),
    )
    with pytest.raises(ConfigError, match="min_lot"):
        load_config(config_dir)


def test_broker_verified_with_missing_values_is_rejected(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "instruments.yaml",
        lambda d: d["instruments"]["XAUUSD"].update({"verification_status": "broker_verified", "tick_value": None}),
    )
    with pytest.raises(ConfigError, match="broker_verified"):
        load_config(config_dir)


def test_complete_spec_may_be_broker_verified_and_has_nothing_missing() -> None:
    spec = InstrumentSpec.model_validate(TEST_ONLY_COMPLETE_INSTRUMENT)
    # commission type 'none' and spread model 'historical_bid_ask' make some fields not applicable.
    assert find_missing(spec) == []


def test_fixed_spread_model_requires_fixed_points() -> None:
    data = copy.deepcopy(TEST_ONLY_COMPLETE_INSTRUMENT)
    data["spread"] = {"model": "fixed_points", "fixed_points": None, "source_category": "user_assumption"}
    with pytest.raises(ValueError, match="spread.fixed_points"):
        InstrumentSpec.model_validate(data)


def test_instrument_key_must_match_symbol(config_dir: Path) -> None:
    edit_yaml(config_dir / "instruments.yaml", lambda d: d["instruments"]["XAUUSD"].update({"symbol": "XAGUSD"}))
    with pytest.raises(ConfigError, match="does not match"):
        load_config(config_dir)


# --- research periods and criteria ----------------------------------------------------


def _set_periods(dev, val, hold):
    def change(d):
        d["periods"] = {
            "development": {"start": dev[0], "end": dev[1]},
            "validation": {"start": val[0], "end": val[1]},
            "holdout": {"start": hold[0], "end": hold[1]},
        }
        d["out_of_sample_checks"] = []     # these tests are about period order only (checks have their own tests)
        d.pop("automated_research", None)  # likewise: the research plan's own date rules are tested in test_research_engine

    return change


def test_chronological_periods_are_accepted(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "research.yaml",
        _set_periods(("2020-01-01", "2022-12-31"), ("2023-01-01", "2023-12-31"), ("2024-01-01", "2024-12-31")),
    )
    periods = load_config(config_dir).research.periods
    assert periods.holdout.is_set()


def test_overlapping_periods_are_rejected(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "research.yaml",
        # validation ends on the day the holdout starts: one shared day is an overlap
        _set_periods(("2020-01-01", "2022-12-31"), ("2023-01-01", "2024-01-01"), ("2024-01-01", "2024-12-31")),
    )
    with pytest.raises(ConfigError, match="must end before holdout"):
        load_config(config_dir)


def test_period_with_start_after_end_is_rejected(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "research.yaml",
        lambda d: d["periods"].update({"holdout": {"start": "2024-12-31", "end": "2024-01-01"}}),
    )
    with pytest.raises(ConfigError, match="after its end"):
        load_config(config_dir)


def test_half_defined_period_is_rejected(config_dir: Path) -> None:
    edit_yaml(config_dir / "research.yaml", lambda d: d["periods"].update({"holdout": {"start": "2024-01-01", "end": None}}))
    with pytest.raises(ConfigError, match="both start and end"):
        load_config(config_dir)


def test_fixed_criteria_must_be_complete(config_dir: Path) -> None:
    edit_yaml(config_dir / "research.yaml",
              lambda d: d["acceptance_criteria"].update({"status": "fixed", "min_profit_factor": None}))
    with pytest.raises(ConfigError, match="marked 'fixed' but missing"):
        load_config(config_dir)


def test_spread_stress_must_include_2x(config_dir: Path) -> None:
    edit_yaml(config_dir / "research.yaml", lambda d: d["cost_stress"].update({"spread_multipliers": [1.0, 1.5]}))
    with pytest.raises(ConfigError, match="must include 2.0"):
        load_config(config_dir)


# --- sessions -------------------------------------------------------------------------


def test_invalid_timezone_is_rejected(config_dir: Path) -> None:
    edit_yaml(config_dir / "sessions.yaml", lambda d: d.update({"broker_server_timezone": "GMT+2"}))
    with pytest.raises(ConfigError, match="IANA"):
        load_config(config_dir)


def test_valid_session_is_accepted(config_dir: Path) -> None:
    edit_yaml(
        config_dir / "sessions.yaml",
        lambda d: d.update({"sessions": {"test": {"start": "22:00", "end": "06:00", "timezone": "Etc/UTC"}}}),
    )
    assert load_config(config_dir).sessions.sessions["test"].start == "22:00"


def test_unquoted_yaml_time_is_rejected(config_dir: Path) -> None:
    # Unquoted 13:30 is read by YAML 1.1 as the base-60 number 810. It must not slip through.
    path = config_dir / "sessions.yaml"
    path.write_text(
        "broker_server_timezone: null\nbroker_timezone_source: null\n"
        "sessions:\n  test:\n    start: 13:30\n    end: \"16:00\"\n    timezone: Etc/UTC\n"
        "session_restrictions: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="start"):
        load_config(config_dir)


# --- configuration hash ---------------------------------------------------------------


def test_config_hash_is_stable_and_detects_changes(config_dir: Path) -> None:
    first = config_hash(load_config(config_dir))
    assert first == config_hash(load_config(config_dir))
    edit_yaml(config_dir / "research.yaml", lambda d: d["account"].update({"risk_per_trade_percent": 0.5}))
    assert config_hash(load_config(config_dir)) != first


# --- out-of-sample checks ------------------------------------------------------------------------------------------


def _with_check(config_dir: Path, **changes) -> Path:
    check = {"name": "t", "status": "fixed", "fixed_on": "2026-12-24", "approved_by": "test", "dataset_id": "d",
             "evaluate": {"start": "2020-05-04", "end": "2022-09-18"}, "warmup_from": "2020-03-30",
             "strategies": ["MLH-2 v0.1"]}
    check.update(changes)
    edit_yaml(config_dir / "research.yaml", lambda d: d.update({"out_of_sample_checks": [check]}))
    return config_dir


def test_the_real_out_of_sample_plan_loads_and_sits_before_development() -> None:
    from marketlab.config import load_config

    c = load_config().research
    check = c.out_of_sample_checks[0]
    assert check.status == "fixed" and check.evaluate.end < c.periods.development.start
    assert check.strategies == ["MLH-1 v0.1", "MLH-2 v0.1", "MLH-3 v0.1"]


@pytest.mark.parametrize("changes, expected", [
    ({"evaluate": {"start": "2020-05-04", "end": "2022-09-19"}}, "must end before the development period"),
    ({"warmup_from": "2020-05-05"}, "warmup_from must be on or before"),
    ({"strategies": []}, "names no strategy"),
    ({"spread_multipliers": [1.5, 2.0]}, "base costs"),
    ({"status": "draft"}, "status"),
])
def test_out_of_sample_check_guards(config_dir: Path, changes, expected) -> None:
    from marketlab.config import load_config

    with pytest.raises(Exception, match=expected):
        load_config(_with_check(config_dir, **changes))


def test_out_of_sample_check_may_not_touch_the_holdout(config_dir: Path) -> None:
    # With periods in time order the development guard already covers this; it matters when no development
    # period is set yet but a holdout is.
    from marketlab.config import load_config

    edit_yaml(config_dir / "research.yaml", lambda d: d.update({"periods": {
        "holdout": {"start": "2021-01-01", "end": "2021-02-01"}}}))
    with pytest.raises(Exception, match="touches the final holdout"):
        load_config(_with_check(config_dir))
