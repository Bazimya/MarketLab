"""One entry point for running a validation on a processed dataset.

Used by the command line (`python -m marketlab validate`) and by the dashboard's "Run a test" button,
so both go through exactly the same checks: readiness first, then the dataset's hash, then the
strategy's timeframe. Nothing here calculates results; it only wires the research modules together.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

from marketlab.backtest.engine import BacktestSettings
from marketlab.backtest.runner import ExperimentOutcome, run_experiment
from marketlab.config import MarketLabConfig, Period, config_hash
from marketlab.instruments.costs import CostModel, CostScenario
from marketlab.instruments.model import InstrumentModel
from marketlab.research.datasets import ResearchDataset, ResearchDatasetError, load_research_dataset
from marketlab.research import experimental, out_of_sample
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import (
    ValidationContext,
    ValidationNotReadyError,
    ValidationOutcome,
    readiness_problems,
    run_final_holdout_evaluation,
    run_validation,
    slice_for_window,
)
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.timeutils import parse_server_timezone


@dataclass
class ValidationJob:
    dataset: ResearchDataset
    outcome: ValidationOutcome


def run_dataset_validation(
    dataset_ref: str,
    *,
    config: MarketLabConfig,
    data_root: Path,
    db_path: Path,
    report_dir: Path,
    strategy_name: str = "MLH-1",
    folds: int = 4,
    parameter_sensitivity: bool = True,
    exclude_error_rows: bool = False,
    final_holdout: bool = False,
    confirm: str = "",
    reason: str = "",
    version_id: str = "",
) -> ValidationJob:
    """Validate an approved strategy, or (with version_id) one of its recorded experimental versions."""
    if strategy_name not in APPROVED_STRATEGIES:
        raise ValueError(f"'{strategy_name}' is not an approved strategy")
    module = APPROVED_STRATEGIES[strategy_name]
    if folds < 1:
        raise ValueError("folds must be at least 1")
    if not final_holdout and (confirm or reason):
        raise ValueError("a confirmation and reason are only used for the final holdout evaluation")
    registry = ExperimentRegistry(db_path)
    strategy = module.strategy_under_test()
    if version_id:
        record = registry.get_strategy_version(version_id)
        if record["base_name"] != strategy_name:
            raise ValueError(f"{version_id} is a version of {record['base_name']}, not {strategy_name}")
        strategy = experimental.build_strategy(record, registry.list_version_events(version_id))
    problems = readiness_problems(config)
    if problems:  # checked before reading any data
        raise ValidationNotReadyError("validation can't start:\n  - " + "\n  - ".join(problems))
    dataset = load_research_dataset(dataset_ref, data_root, exclude_error_rows=exclude_error_rows)
    if dataset.timeframe != module.TIMEFRAME:
        raise ResearchDatasetError(
            f"{module.NAME} needs {module.TIMEFRAME} bars; dataset '{dataset.dataset_id}' is {dataset.timeframe}")
    ctx = ValidationContext(
        bars=dataset.bars, timeframe=dataset.timeframe, dataset_id=dataset.dataset_id, dataset_hash=dataset.sha256,
        config=config, registry=registry, report_dir=report_dir,
        symbol=dataset.instrument, data_info=dataset.data_info,
    )
    if final_holdout:
        outcome = run_final_holdout_evaluation(strategy, ctx, confirm, reason)
    else:
        grid = module.SENSITIVITY_GRID if parameter_sensitivity else None
        outcome = run_validation(strategy, ctx, folds=folds, param_grid=grid)
        if version_id:
            registry.record_version_event(version_id, "validated", f"verdict {outcome.verdict}",
                                          experiment_id=outcome.summary_experiment_id)
    return ValidationJob(dataset, outcome)


def run_dataset_out_of_sample_check(
    dataset_ref: str,
    *,
    config: MarketLabConfig,
    data_root: Path,
    db_path: Path,
    report_dir: Path,
    strategy_name: str,
    check_name: Optional[str] = None,
) -> ValidationJob:
    """Run the fixed out-of-sample plan (config/research.yaml) for one approved strategy."""
    if strategy_name not in APPROVED_STRATEGIES:
        raise ValueError(f"'{strategy_name}' is not an approved strategy")
    module = APPROVED_STRATEGIES[strategy_name]
    check = out_of_sample.find_check(config.research.out_of_sample_checks, check_name)
    problems = readiness_problems(config)
    if problems:  # checked before reading any data
        raise ValidationNotReadyError("the out-of-sample check can't start:\n  - " + "\n  - ".join(problems))
    dataset = load_research_dataset(dataset_ref, data_root)
    if dataset.timeframe != module.TIMEFRAME:
        raise ResearchDatasetError(
            f"{module.NAME} needs {module.TIMEFRAME} bars; dataset '{dataset.dataset_id}' is {dataset.timeframe}")
    ctx = ValidationContext(
        bars=dataset.bars, timeframe=dataset.timeframe, dataset_id=dataset.dataset_id, dataset_hash=dataset.sha256,
        config=config, registry=ExperimentRegistry(db_path), report_dir=report_dir,
        symbol=dataset.instrument, data_info=dataset.data_info,
    )
    return ValidationJob(dataset, out_of_sample.run_out_of_sample_check(check, module.strategy_under_test(), ctx))


# ---------------------------------------------------------------------------------------------------------
# Single backtest (the dashboard's guided "Backtest" workflow and `python -m marketlab backtest`)
# ---------------------------------------------------------------------------------------------------------

MAX_RISK_PERCENT = 10.0
MAX_SPREAD_MULTIPLIER = 5.0


@dataclass
class BacktestRequest:
    """What the user chose. Strategy rules are NOT part of it: an approved version always runs as approved."""

    strategy_name: str
    dataset_id: str
    start: date
    end: date
    starting_balance: float
    risk_percent: float
    spread_multiplier: float = 1.0
    slippage_points: Optional[float] = None   # None = the configured assumption
    name: str = ""
    exclude_error_rows: bool = False


@dataclass
class BacktestJob:
    dataset: ResearchDataset
    outcome: ExperimentOutcome
    settings: dict[str, Any]


def check_backtest_request(request: BacktestRequest, config: MarketLabConfig) -> list[str]:
    """Every problem with a request, in plain words, before any data is read. Empty = OK to run."""
    problems: list[str] = []
    if request.strategy_name not in APPROVED_STRATEGIES:
        problems.append(f"'{request.strategy_name}' is not an approved strategy")
    if request.start > request.end:
        problems.append("the start date is after the end date")
    if not (request.starting_balance > 0):
        problems.append("starting capital must be more than zero")
    if not (0 < request.risk_percent <= MAX_RISK_PERCENT):
        problems.append(f"risk per trade must be more than 0% and at most {MAX_RISK_PERCENT:g}%")
    if not (1.0 <= request.spread_multiplier <= MAX_SPREAD_MULTIPLIER):
        problems.append(f"the spread multiplier must be between 1.0 (configured spread) and {MAX_SPREAD_MULTIPLIER:g}; "
                        "costs can be made harsher than the configured assumption, never lighter")
    spec = config.instruments.instruments.get("XAUUSD")
    configured_slippage = spec.slippage.points if spec else None
    if request.slippage_points is not None:
        if configured_slippage is not None and request.slippage_points < configured_slippage:
            problems.append(f"slippage can't be set below the configured {configured_slippage:g} points")
        if request.slippage_points < 0:
            problems.append("slippage can't be negative")
    if len(request.name) > 80:
        problems.append("the name is longer than 80 characters")
    periods = config.research.periods
    if not periods.holdout.is_set():
        problems.append("no final holdout is defined (research.yaml periods.holdout)")
    elif request.start <= request.end and periods.holdout.overlaps(request.start, request.end):
        problems.append(f"the dates overlap the final holdout ({periods.holdout.start} to {periods.holdout.end}), "
                        "which ordinary research may not use")
    problems += readiness_problems(config)
    return problems


def run_single_backtest(
    request: BacktestRequest, *, config: MarketLabConfig, data_root: Path, db_path: Path, report_dir: Path
) -> BacktestJob:
    """One recorded backtest of an approved strategy on one period, with the user's capital, risk and costs.

    It gets no verdict (only a full validation does). Costs may be made harsher, never lighter.
    """
    problems = check_backtest_request(request, config)
    if problems:
        raise ValidationNotReadyError("the backtest can't run:\n  - " + "\n  - ".join(problems))
    module = APPROVED_STRATEGIES[request.strategy_name]
    dataset = load_research_dataset(request.dataset_id, data_root, exclude_error_rows=request.exclude_error_rows)
    if dataset.timeframe != module.TIMEFRAME:
        raise ResearchDatasetError(
            f"{module.NAME} needs {module.TIMEFRAME} bars; dataset '{dataset.dataset_id}' is {dataset.timeframe}")
    first, last = dataset.bars["time_utc"].min().date(), dataset.bars["time_utc"].max().date()
    if request.start < first or request.end > last:
        raise ResearchDatasetError(f"the dataset covers {first} to {last}; choose dates inside that range")

    spec = config.instruments.instruments[dataset.instrument]
    if request.slippage_points is not None and request.slippage_points != spec.slippage.points:
        spec = spec.model_copy(update={"slippage": spec.slippage.model_copy(
            update={"points": float(request.slippage_points), "source_category": "stress_test"})})
    instrument = InstrumentModel.from_spec(spec)
    clock = parse_server_timezone(config.sessions.broker_server_timezone)  # type: ignore[arg-type]
    scenario = CostScenario("base costs" if request.spread_multiplier == 1.0 else f"spread x{request.spread_multiplier:g}",
                            spread_multiplier=request.spread_multiplier)
    strategy = module.strategy_under_test()
    window = Period(start=request.start, end=request.end)
    bars, start, end_exclusive = slice_for_window(dataset.bars, window, strategy.warmup_bars)
    if bars.empty:
        raise ResearchDatasetError(f"no bars between {request.start} and {request.end}")
    proposals = [p for p in strategy.generate(bars.copy(), strategy.params) if start <= p.signal_time < end_exclusive]
    settings = {
        "name": request.name.strip(),
        "evaluated_window": f"{request.start}..{request.end}",
        "starting_balance": request.starting_balance,
        "risk_per_trade_percent": request.risk_percent,
        "spread_multiplier": request.spread_multiplier,
        "slippage_points": spec.slippage.points,
        "slippage_source": spec.slippage.source_category,
        "strategy_params": dict(strategy.params),
    }
    outcome = run_experiment(
        bars=bars, proposals=proposals, strategy_name=strategy.name, strategy_version=strategy.version,
        dataset_id=dataset.dataset_id, dataset_hash=dataset.sha256, config_hash=config_hash(config),
        instrument=instrument, costs=CostModel(spec, instrument, clock, scenario),
        settings=BacktestSettings(timeframe=dataset.timeframe, starting_balance=request.starting_balance,
                                  risk_per_trade_percent=request.risk_percent),
        periods=config.research.periods, registry=ExperimentRegistry(db_path), report_dir=Path(report_dir) / "backtests",
        sessions=config.sessions, min_trades=config.research.acceptance_criteria.min_trades,
        data_info={**dataset.data_info, "evaluated_window": settings["evaluated_window"], "backtest_settings": settings},
        notes=f'Backtest "{settings["name"]}"' if settings["name"] else "Backtest",
    )
    return BacktestJob(dataset, outcome, settings)
