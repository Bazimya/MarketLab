"""Load and check MarketLab's three YAML configuration files.

What this file does
-------------------
It reads config/instruments.yaml, config/research.yaml and config/sessions.yaml,
and turns each into a Pydantic model: a Python class that checks every value's type
and rules as the file is loaded. A typo, a wrong type or an impossible value
(a negative tick size, overlapping research periods) stops the program with a clear
error, instead of quietly producing wrong research later.

Unknown values are allowed to stay `None` (YAML `null`). That is deliberate:
CLAUDE.md forbids inventing broker values. `find_missing()` lists every value that
is still unknown, so missing information is always visible, never silently zero.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from marketlab.timeutils import parse_server_timezone

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_DIR = PROJECT_ROOT / "config"

SourceCategory = Literal["actual_historical", "broker_specification", "user_assumption", "stress_test"]
VerificationStatus = Literal["missing", "assumed", "user_provided", "broker_verified"]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_HH_MM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ConfigError(Exception):
    """A configuration file is missing, unreadable or contains invalid values."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class StrictModel(BaseModel):
    """Base for all config models: unknown keys are errors (this catches typos)."""

    model_config = ConfigDict(extra="forbid")

    def not_applicable_fields(self) -> set[str]:
        """Fields that may stay empty because another setting makes them irrelevant."""
        return set()


def find_missing(model: BaseModel, prefix: str = "") -> list[str]:
    """Return the dotted path of every value that is still None (unknown).

    Example result: ["instruments.XAUUSD.contract_size", "instruments.XAUUSD.swap.long"].
    """
    skip = model.not_applicable_fields() if isinstance(model, StrictModel) else set()
    missing: list[str] = []
    for name in type(model).model_fields:
        if name in skip:
            continue
        value = getattr(model, name)
        path = f"{prefix}{name}"
        if value is None:
            missing.append(path)
        elif isinstance(value, BaseModel):
            missing.extend(find_missing(value, f"{path}."))
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, BaseModel):
                    missing.extend(find_missing(item, f"{path}.{key}."))
    return missing


def _check_timezone(name: Optional[str]) -> Optional[str]:
    if name is None:
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"'{name}' is not a valid IANA timezone name (e.g. 'Europe/London')") from exc
    return name


def _check_hh_mm(value: Optional[str]) -> Optional[str]:
    if value is not None and not _HH_MM.match(value):
        raise ValueError(f"'{value}' is not a time in quoted \"HH:MM\" 24-hour format")
    return value


# ---------------------------------------------------------------------------
# instruments.yaml
# ---------------------------------------------------------------------------


class BrokerInfo(StrictModel):
    name: Optional[str] = None
    server: Optional[str] = None
    account_currency: Optional[str] = None


class CommissionSpec(StrictModel):
    type: Optional[Literal["per_lot_per_side", "per_lot_round_turn", "none"]] = None
    amount: Optional[float] = Field(default=None, ge=0)
    currency: Optional[str] = None
    source_category: Optional[SourceCategory] = None

    def not_applicable_fields(self) -> set[str]:
        return {"amount", "currency"} if self.type == "none" else set()


class SpreadSpec(StrictModel):
    model: Optional[Literal["historical_bid_ask", "fixed_points"]] = None
    fixed_points: Optional[float] = Field(default=None, ge=0)
    source_category: Optional[SourceCategory] = None

    def not_applicable_fields(self) -> set[str]:
        return {"fixed_points"} if self.model == "historical_bid_ask" else set()


class SlippageSpec(StrictModel):
    points: Optional[float] = Field(default=None, ge=0)
    source_category: Optional[SourceCategory] = None


class SwapSpec(StrictModel):
    method: Optional[Literal["points", "money_per_lot", "percent_per_year"]] = None
    long: Optional[float] = None  # may be negative: the trader pays
    short: Optional[float] = None
    triple_swap_day: Optional[Weekday] = None
    rollover_time: Optional[str] = None
    source_category: Optional[SourceCategory] = None

    def is_swap_free(self) -> bool:
        """Both rates are exactly zero (e.g. an Islamic account): no rollover is ever charged."""
        return self.long == 0 and self.short == 0

    def not_applicable_fields(self) -> set[str]:
        return {"triple_swap_day", "rollover_time"} if self.is_swap_free() else set()

    @field_validator("rollover_time")
    @classmethod
    def _rollover_format(cls, value: Optional[str]) -> Optional[str]:
        return _check_hh_mm(value)


class InstrumentSpec(StrictModel):
    symbol: str
    description: str = ""
    broker: BrokerInfo = Field(default_factory=BrokerInfo)
    specification_source: Optional[str] = None
    verification_status: VerificationStatus = "missing"

    contract_size: Optional[float] = Field(default=None, gt=0)
    tick_size: Optional[float] = Field(default=None, gt=0)
    tick_value: Optional[float] = Field(default=None, gt=0)
    price_precision: Optional[int] = Field(default=None, ge=0)
    min_lot: Optional[float] = Field(default=None, gt=0)
    max_lot: Optional[float] = Field(default=None, gt=0)
    volume_step: Optional[float] = Field(default=None, gt=0)

    commission: CommissionSpec = Field(default_factory=CommissionSpec)
    spread: SpreadSpec = Field(default_factory=SpreadSpec)
    slippage: SlippageSpec = Field(default_factory=SlippageSpec)
    swap: SwapSpec = Field(default_factory=SwapSpec)

    @model_validator(mode="after")
    def _check_consistency(self) -> "InstrumentSpec":
        if self.min_lot is not None and self.max_lot is not None and self.min_lot > self.max_lot:
            raise ValueError(f"min_lot ({self.min_lot}) is larger than max_lot ({self.max_lot})")
        if self.verification_status == "broker_verified":
            missing = find_missing(self)
            if missing:
                raise ValueError(
                    "verification_status is 'broker_verified' but these values are still missing: "
                    + ", ".join(missing)
                )
        return self


class InstrumentsConfig(StrictModel):
    instruments: dict[str, InstrumentSpec]

    @model_validator(mode="after")
    def _keys_match_symbols(self) -> "InstrumentsConfig":
        for key, spec in self.instruments.items():
            if key != spec.symbol:
                raise ValueError(f"instrument key '{key}' does not match its symbol '{spec.symbol}'")
        return self


# ---------------------------------------------------------------------------
# research.yaml
# ---------------------------------------------------------------------------


class Period(StrictModel):
    """A date range in UTC calendar days. Both ends are included."""

    start: Optional[date] = None
    end: Optional[date] = None

    @model_validator(mode="after")
    def _start_before_end(self) -> "Period":
        if (self.start is None) != (self.end is None):
            raise ValueError("a period needs both start and end, or neither")
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError(f"period start {self.start} is after its end {self.end}")
        return self

    def is_set(self) -> bool:
        return self.start is not None and self.end is not None

    def overlaps(self, start: date, end: date) -> bool:
        """True if [start, end] shares at least one day with this period."""
        if not self.is_set():
            return False
        return self.start <= end and start <= self.end  # type: ignore[operator]


class ResearchPeriods(StrictModel):
    development: Period = Field(default_factory=Period)
    validation: Period = Field(default_factory=Period)
    holdout: Period = Field(default_factory=Period)

    @model_validator(mode="after")
    def _chronological(self) -> "ResearchPeriods":
        order = [("development", self.development), ("validation", self.validation), ("holdout", self.holdout)]
        for i, (name_a, a) in enumerate(order):
            for name_b, b in order[i + 1 :]:
                if a.is_set() and b.is_set() and a.end >= b.start:  # type: ignore[operator]
                    raise ValueError(
                        f"{name_a} ({a.start}..{a.end}) must end before {name_b} starts ({b.start}); "
                        "periods must be in time order and must not overlap"
                    )
        return self


class AccountSettings(StrictModel):
    currency: Optional[str] = None
    starting_balance: Optional[float] = Field(default=None, gt=0)
    risk_per_trade_percent: Optional[float] = Field(default=None, gt=0, le=100)
    # Account limits for live trades (marketlab/risk/limits.py). Not used by the research or the backtests.
    daily_loss_limit_percent: Optional[float] = Field(default=None, gt=0, le=100)
    max_open_risk_percent: Optional[float] = Field(default=None, gt=0, le=100)
    max_open_positions: Optional[int] = Field(default=None, ge=1)
    max_exposure_multiple: Optional[float] = Field(default=None, gt=0)


class CostStress(StrictModel):
    spread_multipliers: list[float] = Field(default_factory=lambda: [1.0, 1.5, 2.0])

    @field_validator("spread_multipliers")
    @classmethod
    def _required_multipliers(cls, values: list[float]) -> list[float]:
        if any(v <= 0 for v in values):
            raise ValueError("spread multipliers must be positive")
        for required in (1.0, 1.5, 2.0):
            if required not in values:
                raise ValueError(f"spread_multipliers must include {required} (CLAUDE.md §13)")
        return values


class AcceptanceCriteria(StrictModel):
    status: Literal["not_set", "fixed"] = "not_set"
    fixed_on: Optional[date] = None
    min_trades: Optional[int] = Field(default=None, ge=1)
    min_profit_factor: Optional[float] = Field(default=None, gt=0)
    min_expectancy_r: Optional[float] = None
    max_drawdown_percent: Optional[float] = Field(default=None, gt=0, le=100)
    # Optional extra criteria. null = not used; they are never required for 'fixed'.
    min_ci_lower_expectancy_r: Optional[float] = None
    must_pass_at_spread_multiplier: Optional[float] = Field(default=None, gt=1)

    def not_applicable_fields(self) -> set[str]:
        return {"min_ci_lower_expectancy_r", "must_pass_at_spread_multiplier"}

    @model_validator(mode="after")
    def _fixed_means_complete(self) -> "AcceptanceCriteria":
        if self.status == "fixed":
            missing = find_missing(self)
            if missing:
                raise ValueError("acceptance criteria marked 'fixed' but missing: " + ", ".join(missing))
        return self


class OutOfSampleCheck(StrictModel):
    """An extra test of frozen strategies on data none of them was developed or validated on.

    Fixed BEFORE it runs (owner decision). Its evaluated days must end before the development period starts, so the
    data is genuinely unseen by the research, and may never touch the holdout. The verdict uses the same fixed
    acceptance criteria as validation; nothing here can change a strategy.
    """

    name: str
    status: Literal["fixed"]
    fixed_on: date
    approved_by: str
    dataset_id: str
    evaluate: Period                      # the days whose trades are judged
    warmup_from: date                     # bars from here on may feed indicators; trades before `evaluate` don't count
    strategies: list[str]                 # exact "NAME vVERSION" of approved strategies, frozen defaults only
    spread_multipliers: list[float] = Field(default_factory=lambda: [1.0, 1.5, 2.0])
    note: str = ""

    @model_validator(mode="after")
    def _complete(self) -> "OutOfSampleCheck":
        if not self.evaluate.is_set():
            raise ValueError(f"out-of-sample check '{self.name}' needs evaluate start and end")
        if self.warmup_from > self.evaluate.start:  # type: ignore[operator]
            raise ValueError(f"out-of-sample check '{self.name}': warmup_from must be on or before evaluate.start")
        if not self.strategies:
            raise ValueError(f"out-of-sample check '{self.name}' names no strategy")
        if 1.0 not in self.spread_multipliers:
            raise ValueError(f"out-of-sample check '{self.name}' must include the base costs (1.0)")
        return self


class ScreeningRule(StrictModel):
    """Stage 1 of automated research: a cheap first test on older data. NOT the acceptance criteria."""

    min_trades: int = Field(ge=1)
    min_profit_factor: float = Field(gt=0)
    min_expectancy_r: float
    max_drawdown_percent: float = Field(gt=0, le=100)
    consistency_windows: int = Field(ge=2)          # the screening period cut into this many equal time windows
    min_positive_windows: int = Field(ge=1)          # windows whose average result per trade (R) is above zero
    stress_spread_multiplier: float = Field(gt=1)    # the average result must stay above zero at this spread

    @model_validator(mode="after")
    def _windows(self) -> "ScreeningRule":
        if self.min_positive_windows > self.consistency_windows:
            raise ValueError("min_positive_windows can't exceed consistency_windows")
        return self


class MultipleTesting(StrictModel):
    """Stage 2 bar for automated candidates: every candidate judged on the validation period raises the chance that
    one passes by luck, so each needs a statistical result strong enough for the whole budget (Bonferroni)."""

    family_alpha: float = Field(gt=0, lt=1)          # chance of ANY lucky pass across the whole budget
    validation_budget: int = Field(ge=1)              # most candidates ever judged on this validation period


class ResearchSchedule(StrictModel):
    max_jobs_per_cycle: int = Field(ge=1)
    max_minutes_per_cycle: float = Field(gt=0)
    queued_screens: int = Field(ge=1)                 # keep this many new hypotheses waiting in the queue
    stale_job_minutes: float = Field(gt=0)            # a job "running" longer than this is recorded abandoned
    max_attempts: int = Field(ge=1)


class Refinement(StrictModel):
    """Learning step: a candidate that lost in one market condition gets ONE refined child that skips it."""

    min_parent_trades: int = Field(ge=1)
    min_condition_trades: int = Field(ge=1)
    max_depth: int = Field(ge=0)


class AutomatedResearch(StrictModel):
    """The continuous research engine's fixed plan (owner decision 2026-12-26, strict option).

    Stage 1 screening on `screening`; stage 2 validation on periods.validation with the fixed acceptance criteria
    plus the multiple-testing bar; stage 3 a forward test on live data after the rules were frozen. Fixed before any
    automated candidate is tested; changes only through a recorded owner decision.
    """

    status: Literal["fixed"]
    fixed_on: date
    approved_by: str
    dataset_id: str
    warmup_from: date
    screening: Period
    screening_rule: ScreeningRule
    multiple_testing: MultipleTesting
    validation_stress_multipliers: list[float]
    forward_test_min_trades: int = Field(ge=1)
    schedule: ResearchSchedule
    refinement: Refinement

    @model_validator(mode="after")
    def _complete(self) -> "AutomatedResearch":
        if not self.screening.is_set():
            raise ValueError("automated_research.screening needs start and end")
        if self.warmup_from > self.screening.start:  # type: ignore[operator]
            raise ValueError("automated_research.warmup_from must be on or before screening.start")
        if any(m <= 1 for m in self.validation_stress_multipliers):
            raise ValueError("validation_stress_multipliers are spread multipliers above 1")
        return self


class ResearchConfig(StrictModel):
    account: AccountSettings = Field(default_factory=AccountSettings)
    periods: ResearchPeriods = Field(default_factory=ResearchPeriods)
    cost_stress: CostStress = Field(default_factory=CostStress)
    acceptance_criteria: AcceptanceCriteria = Field(default_factory=AcceptanceCriteria)
    restrictions: list[str] = Field(default_factory=list)
    out_of_sample_checks: list[OutOfSampleCheck] = Field(default_factory=list)
    automated_research: Optional[AutomatedResearch] = None

    @model_validator(mode="after")
    def _automated_research_periods(self) -> "ResearchConfig":
        auto, val, hold = self.automated_research, self.periods.validation, self.periods.holdout
        if auto is None:
            return self
        if val.is_set() and auto.screening.end >= val.start:  # type: ignore[operator]
            raise ValueError("automated_research.screening must end before the validation period starts")
        if hold.overlaps(auto.warmup_from, auto.screening.end):  # type: ignore[arg-type]
            raise ValueError("automated_research.screening touches the final holdout")
        return self

    @model_validator(mode="after")
    def _checks_on_unseen_data(self) -> "ResearchConfig":
        dev, hold = self.periods.development, self.periods.holdout
        for check in self.out_of_sample_checks:
            if dev.is_set() and check.evaluate.end >= dev.start:  # type: ignore[operator]
                raise ValueError(f"out-of-sample check '{check.name}' must end before the development period starts "
                                 f"({dev.start}); later data has already been used by the research")
            if hold.overlaps(check.warmup_from, check.evaluate.end):  # type: ignore[arg-type]
                raise ValueError(f"out-of-sample check '{check.name}' touches the final holdout")
        return self


# ---------------------------------------------------------------------------
# sessions.yaml
# ---------------------------------------------------------------------------


class SessionWindow(StrictModel):
    start: str
    end: str
    timezone: str

    @field_validator("start", "end")
    @classmethod
    def _time_format(cls, value: str) -> str:
        return _check_hh_mm(value)  # type: ignore[return-value]

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        return _check_timezone(value)  # type: ignore[return-value]


class SessionsConfig(StrictModel):
    broker_server_timezone: Optional[str] = None
    broker_timezone_source: Optional[str] = None
    sessions: dict[str, SessionWindow] = Field(default_factory=dict)
    session_restrictions: list[str] = Field(default_factory=list)

    @field_validator("broker_server_timezone")
    @classmethod
    def _valid_server_clock(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            parse_server_timezone(value)  # raises ValueError with a clear message
        return value


# ---------------------------------------------------------------------------
# All configuration together
# ---------------------------------------------------------------------------


class MarketLabConfig(BaseModel):
    instruments: InstrumentsConfig
    research: ResearchConfig
    sessions: SessionsConfig

    def missing_report(self) -> dict[str, list[str]]:
        """Unknown values per config file, for the `status` command and reports."""
        return {
            "instruments.yaml": find_missing(self.instruments),
            "research.yaml": find_missing(self.research),
            "sessions.yaml": find_missing(self.sessions),
        }


def read_yaml(path: Path) -> dict:
    """Read a YAML file that must contain key: value settings at the top level."""
    if not path.is_file():
        raise ConfigError(f"configuration file not found: {path}")
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} is not valid YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain key: value settings at the top level")
    return data


def _validate(model: type[BaseModel], path: Path) -> BaseModel:
    try:
        return model.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise ConfigError(f"{path.name} has invalid values:\n{exc}") from exc


def load_config(config_dir: Path = DEFAULT_CONFIG_DIR) -> MarketLabConfig:
    """Load and check all three configuration files from `config_dir`."""
    config_dir = Path(config_dir)
    return MarketLabConfig(
        instruments=_validate(InstrumentsConfig, config_dir / "instruments.yaml"),
        research=_validate(ResearchConfig, config_dir / "research.yaml"),
        sessions=_validate(SessionsConfig, config_dir / "sessions.yaml"),
    )


def config_hash(config: MarketLabConfig) -> str:
    """A SHA-256 fingerprint of the loaded configuration.

    Recorded with every experiment, so a result can always be traced back to the
    exact settings that produced it. Any change to any value changes the hash.
    """
    canonical = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
