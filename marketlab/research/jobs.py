"""One entry point for running a validation on a processed dataset.

Used by the command line (`python -m marketlab validate`) and by the dashboard's "Run a test" button,
so both go through exactly the same checks: readiness first, then the dataset's hash, then the
strategy's timeframe. Nothing here calculates results; it only wires the research modules together.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from marketlab.config import MarketLabConfig
from marketlab.research.datasets import ResearchDataset, ResearchDatasetError, load_research_dataset
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import (
    ValidationContext,
    ValidationNotReadyError,
    ValidationOutcome,
    readiness_problems,
    run_final_holdout_evaluation,
    run_validation,
)
from marketlab.strategies import APPROVED_STRATEGIES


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
) -> ValidationJob:
    if strategy_name not in APPROVED_STRATEGIES:
        raise ValueError(f"'{strategy_name}' is not an approved strategy")
    module = APPROVED_STRATEGIES[strategy_name]
    if folds < 1:
        raise ValueError("folds must be at least 1")
    if not final_holdout and (confirm or reason):
        raise ValueError("a confirmation and reason are only used for the final holdout evaluation")
    problems = readiness_problems(config)
    if problems:  # checked before reading any data
        raise ValidationNotReadyError("validation can't start:\n  - " + "\n  - ".join(problems))
    dataset = load_research_dataset(dataset_ref, data_root, exclude_error_rows=exclude_error_rows)
    if dataset.timeframe != module.TIMEFRAME:
        raise ResearchDatasetError(
            f"{module.NAME} needs {module.TIMEFRAME} bars; dataset '{dataset.dataset_id}' is {dataset.timeframe}")
    ctx = ValidationContext(
        bars=dataset.bars, timeframe=dataset.timeframe, dataset_id=dataset.dataset_id, dataset_hash=dataset.sha256,
        config=config, registry=ExperimentRegistry(db_path), report_dir=report_dir,
        symbol=dataset.instrument, data_info=dataset.data_info,
    )
    strategy = module.strategy_under_test()
    if final_holdout:
        outcome = run_final_holdout_evaluation(strategy, ctx, confirm, reason)
    else:
        grid = module.SENSITIVITY_GRID if parameter_sensitivity else None
        outcome = run_validation(strategy, ctx, folds=folds, param_grid=grid)
    return ValidationJob(dataset, outcome)
