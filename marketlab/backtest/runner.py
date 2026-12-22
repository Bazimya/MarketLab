"""Run a backtest as a recorded experiment.

`run_experiment()` ties everything together and enforces the research rules:
1. the tested date range must lie outside the final holdout (Rule 8);
2. the experiment is recorded in the registry BEFORE it runs, so a crash still leaves a
   'failed' record (Rule 9);
3. the backtest runs, metrics are computed, and text + HTML reports are written;
4. the experiment is finished with its metrics. A failure is recorded as failed, never hidden.

`load_processed_dataset()` reads an M2 processed CSV. A dataset with error-flagged rows
is refused unless the caller explicitly excludes them. Such exclusions are counted and
stored with the experiment (docs/DECISIONS.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

import pandas as pd

from marketlab.backtest.engine import BacktestResult, BacktestSettings, run_backtest
from marketlab.backtest.metrics import compute_metrics
from marketlab.backtest.report import build_report_data, render_html, render_text
from marketlab.config import ResearchPeriods, SessionsConfig
from marketlab.data.validation import CHECKS
from marketlab.instruments.costs import CostModel
from marketlab.instruments.model import InstrumentModel
from marketlab.research.holdout import HoldoutAccessError, HoldoutGrant, ensure_outside_holdout, verify_grant
from marketlab.research.registry import ExperimentRegistry
from marketlab.signals import TradeProposal

ERROR_CHECKS = {name for name, (severity, _) in CHECKS.items() if severity == "error"}


class DatasetQualityError(Exception):
    """The dataset contains error-flagged rows and they were not explicitly excluded."""


def load_processed_dataset(path: Path, exclude_error_rows: bool = False) -> tuple[pd.DataFrame, dict[str, Any]]:
    # flags is read as text: in a clean dataset every flag is empty, which pandas would otherwise read as numbers.
    frame = pd.read_csv(path, keep_default_na=False, na_values=[""], dtype={"flags": "string"})
    flags = frame["flags"].fillna("").astype(str)
    is_error = flags.map(lambda f: any(name in ERROR_CHECKS for name in f.split(";") if name))
    info = {"rows_in_file": int(len(frame)), "error_rows": int(is_error.sum()), "excluded_error_rows": 0}
    if is_error.any():
        if not exclude_error_rows:
            raise DatasetQualityError(
                f"{int(is_error.sum())} rows have error flags. Investigate them, or pass exclude_error_rows=True "
                "to exclude them explicitly (the exclusion is recorded with the experiment)."
            )
        frame = frame[~is_error]
        info["excluded_error_rows"] = int(is_error.sum())
    bars = pd.DataFrame(
        {
            "time_utc": pd.to_datetime(frame["time_utc"], utc=True),
            "open": frame["open"].astype(float),
            "high": frame["high"].astype(float),
            "low": frame["low"].astype(float),
            "close": frame["close"].astype(float),
            "spread": pd.to_numeric(frame["spread"], errors="coerce"),
        }
    ).reset_index(drop=True)
    return bars, info


@dataclass
class ExperimentOutcome:
    experiment_id: str
    result: BacktestResult
    metrics: dict[str, Any]
    text_report: Path
    html_report: Path


def run_experiment(
    *,
    bars: pd.DataFrame,
    proposals: Sequence[TradeProposal],
    strategy_name: str,
    strategy_version: str,
    dataset_id: str,
    dataset_hash: str,
    config_hash: str,
    instrument: InstrumentModel,
    costs: CostModel,
    settings: BacktestSettings,
    periods: ResearchPeriods,
    registry: ExperimentRegistry,
    report_dir: Path,
    sessions: Optional[SessionsConfig] = None,
    min_trades: Optional[int] = None,
    data_info: Optional[dict[str, Any]] = None,
    notes: str = "",
    holdout_grant: Optional[HoldoutGrant] = None,
) -> ExperimentOutcome:
    start, end = bars["time_utc"].min(), bars["time_utc"].max()
    if holdout_grant is None:
        ensure_outside_holdout(start, end, periods)  # raises before anything is recorded or run
    else:
        verify_grant(holdout_grant, registry)  # only open_final_holdout() can produce a valid grant
        # Warm-up bars before the holdout are ordinary (non-holdout) data; nothing after it is allowed.
        if end.date() > holdout_grant.period.end or end.date() < holdout_grant.period.start:
            raise HoldoutAccessError("a final-holdout run must end inside the granted holdout period")

    experiment_id = registry.start_experiment(
        strategy_name=strategy_name,
        strategy_version=strategy_version,
        dataset_id=dataset_id,
        dataset_hash=dataset_hash,
        config_hash=config_hash,
        date_range_start=start.date(),
        date_range_end=end.date(),
        timeframes=[settings.timeframe],
        cost_assumptions=costs.describe(),
        notes=notes,
    )
    try:
        result = run_backtest(bars, proposals, instrument, costs, settings, sessions)
        metrics = compute_metrics(result.trades, settings.starting_balance, start, end, sessions)
        context = {
            "experiment_id": experiment_id,
            "strategy_name": strategy_name,
            "strategy_version": strategy_version,
            "dataset_id": dataset_id,
            "dataset_hash": dataset_hash,
            "min_trades": min_trades,
            "data_info": data_info or {},
        }
        data = build_report_data(result, metrics, context)
        report_dir.mkdir(parents=True, exist_ok=True)
        text_path = report_dir / f"{experiment_id}.txt"
        html_path = report_dir / f"{experiment_id}.html"
        text_path.write_text(render_text(data), encoding="utf-8")
        html_path.write_text(render_html(data, result.equity), encoding="utf-8")
        # The trade list as calculated by the engine, for charts in the dashboard (no recalculation there).
        result.trades.to_csv(report_dir / f"{experiment_id}.trades.csv", index=False)
    except Exception as exc:
        registry.finish_experiment(experiment_id, status="failed", notes=f"{notes}\nFAILED: {exc!r}".strip())
        raise

    stored = {k: v for k, v in metrics.items()}
    stored["data_info"] = data_info or {}
    stored["rejected_proposals"] = len(result.rejected)
    registry.finish_experiment(
        experiment_id,
        status="completed",
        trade_count=int(metrics["trades"]),
        metrics=json.loads(json.dumps(stored, default=str)),
        validation_status="not validated (single backtest; M5 validation not run)",
        verdict=None,
    )
    return ExperimentOutcome(experiment_id, result, metrics, text_path, html_path)
