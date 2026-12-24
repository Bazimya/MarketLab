"""M5 research validation: is a backtest result robust, and does it meet the fixed criteria?

What this file does
-------------------
`run_validation()` evaluates an approved strategy WITHOUT touching the final holdout:

1. Walk-forward: the development period is cut into consecutive, non-overlapping time
   windows (never shuffled), and the strategy is run on each separately to see whether
   results are stable over time.
2. Out-of-sample: the strategy is run on the validation period, which comes after the
   development period.
3. Cost sensitivity: the validation run is repeated with the spread multiplied by each value
   in research.yaml `cost_stress.spread_multipliers` (at least 1.0, 1.5, 2.0), plus one
   zero-cost run labelled "comparison only".
4. Parameter sensitivity (optional): each approved parameter is varied one at a time, on the
   development period only. The results are REPORTED, never used to pick the best value.
5. Uncertainty: a bootstrap (resampling the trades 10,000 times with a fixed seed) gives a
   95% interval for the average result per trade in R.
6. Verdict: the base-cost validation-period result is compared with the acceptance criteria
   fixed in research.yaml:
       INVALID       strategy not approved, or a run failed (data or method problem)
       INCONCLUSIVE  fewer trades than the fixed minimum sample size
       PASS          every fixed criterion met
       FAIL          otherwise
   A PASS means only that the predefined historical criteria were met.

Every run is recorded as its own experiment, and the summary is recorded with its verdict.

The strategy only ever receives the bars of the window being tested, plus `warmup_bars`
earlier bars for indicators. Proposals whose signal falls outside the window are dropped
and counted. Trades still open at a window's end are closed there, so no run ever sees
data from a later period.

`run_final_holdout_evaluation()` is the separate, owner-invoked final step. It needs the
exact confirmation sentence and is recorded as a holdout access.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from marketlab.backtest.engine import BacktestSettings
from marketlab.backtest.runner import run_experiment
from marketlab.config import AcceptanceCriteria, MarketLabConfig, Period, config_hash
from marketlab.instruments.costs import CostModel, CostScenario
from marketlab.instruments.model import InstrumentModel, MissingSpecificationError
from marketlab.research.holdout import open_final_holdout
from marketlab.research.registry import ExperimentRegistry
from marketlab.signals import TradeProposal
from marketlab.timeutils import parse_server_timezone

StrategyFn = Callable[[pd.DataFrame, Mapping[str, Any]], Sequence[TradeProposal]]
BOOTSTRAP_SEED = 20261222
BOOTSTRAP_SAMPLES = 10_000


class ValidationNotReadyError(Exception):
    """Validation can't start: required configuration or decisions are missing."""


@dataclass(frozen=True)
class StrategyUnderTest:
    name: str
    version: str
    generate: StrategyFn
    params: Mapping[str, Any] = field(default_factory=dict)
    warmup_bars: int = 0
    approved: bool = False  # set True only for a strategy version the owner approved (docs/DECISIONS.md)
    # An experimental version (marketlab/research/experimental.py) is judged against the same criteria
    # without being approved; it can never reach the final holdout until the owner approves it.
    experimental: bool = False
    definition: Optional[Mapping[str, Any]] = None


@dataclass
class ValidationContext:
    bars: pd.DataFrame              # the full processed dataset (UTC), e.g. from load_processed_dataset
    timeframe: str
    dataset_id: str
    dataset_hash: str
    config: MarketLabConfig
    registry: ExperimentRegistry
    report_dir: Path
    symbol: str = "XAUUSD"
    data_info: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationOutcome:
    summary_experiment_id: str
    verdict: str
    checks: list[dict[str, Any]]
    reasons: list[str]
    runs: list[dict[str, Any]]
    summary: dict[str, Any]
    text_report: Path
    html_report: Path


# ---------------------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------------------


def readiness_problems(config: MarketLabConfig, symbol: str = "XAUUSD") -> list[str]:
    """Everything that must be settled before validation may run. An empty list means ready."""
    problems: list[str] = []
    research = config.research
    if research.acceptance_criteria.status != "fixed":
        problems.append("acceptance criteria are not fixed (research.yaml acceptance_criteria.status)")
    for name in ("development", "validation", "holdout"):
        if not getattr(research.periods, name).is_set():
            problems.append(f"research period '{name}' is not defined (research.yaml periods.{name})")
    account = research.account
    if account.starting_balance is None or account.risk_per_trade_percent is None or account.currency is None:
        problems.append("account currency, starting balance and risk per trade must be set (research.yaml account)")
    if config.sessions.broker_server_timezone is None:
        problems.append("broker server timezone is unresolved (sessions.yaml broker_server_timezone)")
    spec = config.instruments.instruments.get(symbol)
    if spec is None:
        problems.append(f"instrument {symbol} is not configured")
        return problems
    try:
        instrument = InstrumentModel.from_spec(spec)
        clock = parse_server_timezone(config.sessions.broker_server_timezone) if config.sessions.broker_server_timezone else None
        CostModel(spec, instrument, clock)
        if account.currency is not None and account.currency != instrument.account_currency:
            problems.append(f"research account currency {account.currency} differs from instrument account currency "
                            f"{instrument.account_currency}")
    except MissingSpecificationError as exc:
        problems.append(str(exc))
    return problems


# ---------------------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------------------


def walk_forward_windows(period: Period, folds: int) -> list[Period]:
    """Split a period into `folds` consecutive, non-overlapping windows of (nearly) equal days."""
    if folds < 1:
        raise ValueError("folds must be at least 1")
    total_days = (period.end - period.start).days + 1  # type: ignore[operator]
    if folds > total_days:
        raise ValueError("more folds than days in the period")
    base, extra = divmod(total_days, folds)
    windows, start = [], period.start
    for i in range(folds):
        length = base + (1 if i < extra else 0)
        end = start + timedelta(days=length - 1)  # type: ignore[operator]
        windows.append(Period(start=start, end=end))
        start = end + timedelta(days=1)
    return windows


def slice_for_window(bars: pd.DataFrame, window: Period, warmup_bars: int) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Bars of the window plus up to `warmup_bars` earlier bars. Nothing after the window."""
    start = pd.Timestamp(window.start, tz="UTC")
    end_exclusive = pd.Timestamp(window.end, tz="UTC") + pd.Timedelta(days=1)  # type: ignore[arg-type]
    times = bars["time_utc"]
    inside = np.flatnonzero(((times >= start) & (times < end_exclusive)).to_numpy())
    if len(inside) == 0:
        return bars.iloc[0:0], start, end_exclusive
    first = max(0, int(inside[0]) - warmup_bars)
    return bars.iloc[first : int(inside[-1]) + 1].reset_index(drop=True), start, end_exclusive


def bootstrap_ci(values: Sequence[float], level: float = 0.95, samples: int = BOOTSTRAP_SAMPLES,
                 seed: int = BOOTSTRAP_SEED) -> tuple[Optional[float], Optional[float]]:
    """Percentile bootstrap interval for the mean. Deterministic (fixed seed).

    Limitation: it treats trades as independent. Streaky results make the true uncertainty larger.
    """
    data = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=float)
    if len(data) < 2:
        return None, None
    rng = np.random.default_rng(seed)
    means = rng.choice(data, size=(samples, len(data)), replace=True).mean(axis=1)
    tail = (1 - level) / 2 * 100
    return float(np.percentile(means, tail)), float(np.percentile(means, 100 - tail))


def check_criteria(
    metrics: dict[str, Any],
    criteria: AcceptanceCriteria,
    ci_lower: Optional[float],
    stress_metrics: Optional[dict[str, Any]],
    approved: bool,
    failed_runs: Sequence[str],
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Compare results with the fixed criteria. Returns (verdict, checks, reasons)."""
    checks: list[dict[str, Any]] = []

    def add(name: str, required: Any, actual: Any, passed: bool) -> None:
        checks.append({"criterion": name, "required": required, "actual": actual, "passed": bool(passed)})

    trades = int(metrics.get("trades", 0))
    pf = metrics.get("profit_factor")
    pf_pass = (pf is None and trades > 0 and metrics.get("losing_trades", 0) == 0) or (pf is not None and pf >= criteria.min_profit_factor)
    add("min_trades", criteria.min_trades, trades, trades >= criteria.min_trades)  # type: ignore[operator]
    add("min_profit_factor", criteria.min_profit_factor, pf if pf is not None else ("no losing trades" if trades else None), pf_pass)
    exp_r = metrics.get("expectancy_r")
    add("min_expectancy_r", criteria.min_expectancy_r, exp_r, exp_r is not None and exp_r >= criteria.min_expectancy_r)  # type: ignore[operator]
    dd = metrics.get("max_drawdown_percent")
    add("max_drawdown_percent", criteria.max_drawdown_percent, dd,
        dd is not None and dd <= criteria.max_drawdown_percent)  # type: ignore[operator]
    if criteria.min_ci_lower_expectancy_r is not None:
        add("min_ci_lower_expectancy_r", criteria.min_ci_lower_expectancy_r, ci_lower,
            ci_lower is not None and ci_lower >= criteria.min_ci_lower_expectancy_r)
    if criteria.must_pass_at_spread_multiplier is not None:
        sm = stress_metrics or {}
        s_pf, s_exp = sm.get("profit_factor"), sm.get("expectancy_r")
        s_pass = (s_pf is not None and s_pf >= criteria.min_profit_factor  # type: ignore[operator]
                  and s_exp is not None and s_exp >= criteria.min_expectancy_r)  # type: ignore[operator]
        add(f"passes_at_{criteria.must_pass_at_spread_multiplier}x_spread", "profit factor and expectancy criteria",
            {"profit_factor": s_pf, "expectancy_r": s_exp}, s_pass)

    reasons: list[str] = []
    if not approved:
        reasons.append("the strategy version is not marked as approved by the owner")
    if failed_runs:
        reasons.append("these runs failed: " + "; ".join(failed_runs))
    if reasons:
        return "INVALID", checks, reasons
    if trades < criteria.min_trades:  # type: ignore[operator]
        return "INCONCLUSIVE", checks, [f"only {trades} trades; the fixed minimum is {criteria.min_trades}"]
    failed = [c["criterion"] for c in checks if not c["passed"]]
    if failed:
        return "FAIL", checks, ["criteria not met: " + ", ".join(failed)]
    return "PASS", checks, ["all fixed criteria met (historical result only; not a guarantee of future profit)"]


# ---------------------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------------------


class _Runner:
    """Runs one strategy on one window under one cost scenario, recording an experiment."""

    def __init__(self, strategy: StrategyUnderTest, ctx: ValidationContext, summary_id: str, holdout_grant=None) -> None:
        cfg = ctx.config
        self.strategy, self.ctx, self.summary_id, self.grant = strategy, ctx, summary_id, holdout_grant
        self.spec = cfg.instruments.instruments[ctx.symbol]
        self.instrument = InstrumentModel.from_spec(self.spec)
        self.clock = parse_server_timezone(cfg.sessions.broker_server_timezone)  # type: ignore[arg-type]
        self.settings = BacktestSettings(
            timeframe=ctx.timeframe,
            starting_balance=cfg.research.account.starting_balance,  # type: ignore[arg-type]
            risk_per_trade_percent=cfg.research.account.risk_per_trade_percent,  # type: ignore[arg-type]
        )
        self.config_hash = config_hash(cfg)
        self.report_dir = ctx.report_dir / f"validation_{summary_id}"
        self.failed: list[str] = []

    def run(self, label: str, window: Period, scenario: CostScenario, params: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
        params = dict(self.strategy.params if params is None else params)
        bars, start, end_exclusive = slice_for_window(self.ctx.bars, window, self.strategy.warmup_bars)
        record: dict[str, Any] = {"label": label, "window": f"{window.start}..{window.end}", "scenario": scenario.name,
                                  "spread_multiplier": scenario.spread_multiplier, "zero_cost": scenario.zero_cost,
                                  "params": params}
        if bars.empty:
            self.failed.append(f"{label}: no bars in {record['window']}")
            record.update({"error": "no bars in window", "metrics": {"trades": 0}, "r_multiples": []})
            return record
        try:
            proposals = list(self.strategy.generate(bars.copy(), params))
            kept = [p for p in proposals if start <= p.signal_time < end_exclusive]
            outcome = run_experiment(
                bars=bars, proposals=kept, strategy_name=self.strategy.name, strategy_version=self.strategy.version,
                dataset_id=self.ctx.dataset_id, dataset_hash=self.ctx.dataset_hash, config_hash=self.config_hash,
                instrument=self.instrument, costs=CostModel(self.spec, self.instrument, self.clock, scenario),
                settings=self.settings, periods=self.ctx.config.research.periods, registry=self.ctx.registry,
                report_dir=self.report_dir, sessions=self.ctx.config.sessions,
                min_trades=self.ctx.config.research.acceptance_criteria.min_trades,
                data_info={**self.ctx.data_info, "evaluated_window": record["window"]}, notes=f"M5 {label} (validation summary {self.summary_id})",
                holdout_grant=self.grant,
            )
        except Exception as exc:  # recorded and reported, never hidden
            self.failed.append(f"{label}: {exc}")
            record.update({"error": repr(exc), "metrics": {"trades": 0}, "r_multiples": []})
            return record
        trades = outcome.result.trades
        record.update(
            {
                "experiment_id": outcome.experiment_id,
                "proposals_outside_window_dropped": len(proposals) - len(kept),
                "metrics": outcome.metrics,
                "r_multiples": [] if trades.empty else trades["r_multiple"].astype(float).tolist(),
                "report": str(outcome.text_report),
            }
        )
        return record


def _scenario(multiplier: float) -> CostScenario:
    return CostScenario("base costs" if multiplier == 1.0 else f"spread x{multiplier}", spread_multiplier=multiplier)


def run_validation(
    strategy: StrategyUnderTest,
    ctx: ValidationContext,
    folds: int = 4,
    param_grid: Optional[Mapping[str, Sequence[Any]]] = None,
) -> ValidationOutcome:
    problems = readiness_problems(ctx.config, ctx.symbol)
    if problems:
        raise ValidationNotReadyError("validation can't start:\n  - " + "\n  - ".join(problems))
    research = ctx.config.research
    dev, val, criteria = research.periods.development, research.periods.validation, research.acceptance_criteria

    summary_id = ctx.registry.start_experiment(
        strategy_name=strategy.name, strategy_version=strategy.version, dataset_id=ctx.dataset_id,
        dataset_hash=ctx.dataset_hash, config_hash=config_hash(ctx.config),
        date_range_start=dev.start, date_range_end=val.end, timeframes=[ctx.timeframe],  # type: ignore[arg-type]
        cost_assumptions={"spread_multipliers": research.cost_stress.spread_multipliers, "zero_cost_comparison": True},
        notes="M5 validation summary",
    )
    try:
        runner = _Runner(strategy, ctx, summary_id)
        runs: list[dict[str, Any]] = []
        base = _scenario(1.0)
        for i, window in enumerate(walk_forward_windows(dev, folds), start=1):  # type: ignore[arg-type]
            runs.append({**runner.run(f"walk-forward fold {i}/{folds}", window, base), "group": "walk_forward"})
        runs.append({**runner.run("development (full)", dev, base), "group": "development"})  # type: ignore[arg-type]

        multipliers = list(research.cost_stress.spread_multipliers)
        if criteria.must_pass_at_spread_multiplier and criteria.must_pass_at_spread_multiplier not in multipliers:
            multipliers.append(criteria.must_pass_at_spread_multiplier)
        by_multiplier: dict[float, dict[str, Any]] = {}
        for m in sorted(multipliers):
            record = {**runner.run(f"validation, {_scenario(m).name}", val, _scenario(m)), "group": "cost_sensitivity"}  # type: ignore[arg-type]
            by_multiplier[m] = record
            runs.append(record)
        runs.append({**runner.run("validation, zero-cost comparison", val,  # type: ignore[arg-type]
                                  CostScenario("ZERO-COST COMPARISON ONLY", zero_cost=True)), "group": "zero_cost"})

        for name, values in (param_grid or {}).items():
            for value in values:
                params = {**strategy.params, name: value}
                runs.append({**runner.run(f"parameter {name}={value}", dev, base, params), "group": "parameter_sensitivity"})  # type: ignore[arg-type]

        headline = by_multiplier[1.0]
        ci = bootstrap_ci(headline["r_multiples"])
        stress = by_multiplier.get(criteria.must_pass_at_spread_multiplier)["metrics"] if criteria.must_pass_at_spread_multiplier else None  # type: ignore[index]
        verdict, checks, reasons = check_criteria(headline["metrics"], criteria, ci[0], stress,
                                                  strategy.approved or strategy.experimental, runner.failed)
        if strategy.experimental and not strategy.approved:
            reasons = reasons + ["EXPERIMENTAL version, not approved: this result is research evidence only, "
                                 "and the development-period runs are in-sample for a change found on development data"]

        folds_metrics = [r["metrics"] for r in runs if r["group"] == "walk_forward"]
        summary = {
            "verdict": verdict,
            "reasons": reasons,
            "checks": checks,
            "headline": {k: headline["metrics"].get(k) for k in
                         ("trades", "net_profit", "profit_factor", "expectancy_r", "max_drawdown_percent", "win_rate")},
            "expectancy_r_95ci": ci,
            "walk_forward_positive_folds": sum(1 for m in folds_metrics if (m.get("expectancy_r") or 0) > 0),
            "walk_forward_folds": len(folds_metrics),
            "failed_runs": runner.failed,
            "component_experiments": [r.get("experiment_id") for r in runs if r.get("experiment_id")],
            "data_info": ctx.data_info,
        }
        if strategy.experimental:
            summary["experimental_version"] = dict(strategy.definition or {})
    except Exception as exc:
        ctx.registry.finish_experiment(summary_id, status="failed", notes=f"M5 validation summary\nFAILED: {exc!r}")
        raise

    ctx.registry.finish_experiment(summary_id, status="completed", trade_count=int(summary["headline"]["trades"] or 0),
                                   metrics=json.loads(json.dumps(summary, default=str)),
                                   validation_status=("EXPERIMENTAL version: M5 validation (not approved, holdout untouched)"
                                                      if strategy.experimental and not strategy.approved
                                                      else "M5 validation (holdout untouched)"), verdict=verdict)
    text, page = _write_reports(ctx, summary_id, strategy, verdict, checks, reasons, runs, summary, ci, holdout=False)
    return ValidationOutcome(summary_id, verdict, checks, reasons, runs, summary, text, page)


def run_final_holdout_evaluation(
    strategy: StrategyUnderTest, ctx: ValidationContext, confirmation: str, reason: str
) -> ValidationOutcome:
    """The owner's one-time final test on the untouched holdout. Recorded as a holdout access."""
    problems = readiness_problems(ctx.config, ctx.symbol)
    if problems:
        raise ValidationNotReadyError("final evaluation can't start:\n  - " + "\n  - ".join(problems))
    if not strategy.approved:  # checked BEFORE the holdout is opened, so a refused attempt uses nothing up
        raise ValidationNotReadyError(
            f"{strategy.name} v{strategy.version} is not approved by the owner; only an approved version may "
            "be evaluated on the final holdout")
    research = ctx.config.research
    criteria = research.acceptance_criteria
    grant = open_final_holdout(research.periods, ctx.registry, reason, confirmation)
    holdout = grant.period
    summary_id = ctx.registry.start_experiment(
        strategy_name=strategy.name, strategy_version=strategy.version, dataset_id=ctx.dataset_id,
        dataset_hash=ctx.dataset_hash, config_hash=config_hash(ctx.config), date_range_start=holdout.start,  # type: ignore[arg-type]
        date_range_end=holdout.end, timeframes=[ctx.timeframe], cost_assumptions={"final_holdout": True},  # type: ignore[arg-type]
        notes=f"M5 FINAL HOLDOUT evaluation (holdout event {grant.event_id})",
    )
    try:
        runner = _Runner(strategy, ctx, summary_id, holdout_grant=grant)
        runs = [{**runner.run("final holdout, base costs", holdout, _scenario(1.0)), "group": "final_holdout"}]
        stress = None
        if criteria.must_pass_at_spread_multiplier:
            m = criteria.must_pass_at_spread_multiplier
            runs.append({**runner.run(f"final holdout, {_scenario(m).name}", holdout, _scenario(m)), "group": "final_holdout"})
            stress = runs[-1]["metrics"]
        ci = bootstrap_ci(runs[0]["r_multiples"])
        verdict, checks, reasons = check_criteria(runs[0]["metrics"], criteria, ci[0], stress, strategy.approved, runner.failed)
        summary = {"verdict": verdict, "reasons": reasons, "checks": checks, "holdout": f"{holdout.start}..{holdout.end}",
                   "holdout_event_id": grant.event_id, "expectancy_r_95ci": ci,
                   "headline": {k: runs[0]["metrics"].get(k) for k in ("trades", "net_profit", "profit_factor", "expectancy_r", "max_drawdown_percent")},
                   "failed_runs": runner.failed}
    except Exception as exc:
        ctx.registry.finish_experiment(summary_id, status="failed", notes=f"FINAL HOLDOUT evaluation FAILED: {exc!r}")
        raise
    ctx.registry.finish_experiment(summary_id, status="completed", trade_count=int(summary["headline"]["trades"] or 0),
                                   metrics=json.loads(json.dumps(summary, default=str)),
                                   validation_status="FINAL HOLDOUT evaluation", verdict=verdict)
    text, page = _write_reports(ctx, summary_id, strategy, verdict, checks, reasons, runs, summary, ci, holdout=True)
    return ValidationOutcome(summary_id, verdict, checks, reasons, runs, summary, text, page)


# ---------------------------------------------------------------------------------------
# Final report
# ---------------------------------------------------------------------------------------

WEAKNESSES = [
    "Results come from bar data; the order of prices inside a bar is unknown (ambiguous trades counted as losses).",
    "Spreads, slippage and swap follow the configured model; check their source categories and verification status.",
    "The bootstrap interval treats trades as independent; streaky results make true uncertainty larger.",
    "Drawdown is measured on closed trades only; open-trade losses can make it larger.",
    "Walk-forward windows test stability over time, not every possible market condition.",
    "A PASS is a historical result only. It does not promise future profitability.",
]


OUT_OF_SAMPLE_WEAKNESSES = [
    "One older period only: it does not cover every market condition, and gold in 2020-2022 may differ from today.",
    "The data was unseen by MarketLab's research, but the strategies use general trading ideas that people formed "
    "over many years, possibly including this period.",
]


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.4f}" if abs(value) < 10 else f"{value:,.2f}"
    return str(value)


def _write_reports(ctx, summary_id, strategy, verdict, checks, reasons, runs, summary, ci, holdout: bool,
                   out_of_sample=None) -> tuple[Path, Path]:
    research = ctx.config.research
    title = ('FINAL HOLDOUT EVALUATION' if holdout else 'OUT-OF-SAMPLE CHECK' if out_of_sample is not None
             else 'VALIDATION REPORT')
    spec = ctx.config.instruments.instruments[ctx.symbol]
    lines = [
        "=" * 78,
        f"MARKETLAB {title}  -  VERDICT: {verdict}",
        "=" * 78,
        f"Strategy tested:   {strategy.name} v{strategy.version}  (approved by owner: {strategy.approved})",
        f"Parameters:        {dict(strategy.params)}",
        *([f"EXPERIMENTAL:      {(strategy.definition or {}).get('label', '')} - built on "
           f"{(strategy.definition or {}).get('base', '')}",
           f"What changed:      {(strategy.definition or {}).get('change_text', '')}",
           f"Why:               {(strategy.definition or {}).get('reason', '')}"] if strategy.experimental else []),
        f"Data:              {ctx.dataset_id}  sha256 {ctx.dataset_hash[:16]}...  timeframe {ctx.timeframe}",
        f"Data notes:        {ctx.data_info or 'none'}",
        f"Periods:           development {research.periods.development.start}..{research.periods.development.end}, "
        f"validation {research.periods.validation.start}..{research.periods.validation.end}, "
        f"holdout {research.periods.holdout.start}..{research.periods.holdout.end} "
        f"({'USED in this evaluation' if holdout else 'NOT accessed'})",
        *([f"Out-of-sample:     plan '{out_of_sample.name}' (fixed {out_of_sample.fixed_on}, {out_of_sample.approved_by}); "
           f"evaluated {out_of_sample.evaluate.start}..{out_of_sample.evaluate.end}, warm-up bars from "
           f"{out_of_sample.warmup_from} (server time). Before the development period: never used to build or "
           "validate any strategy.",
           f"Plan note:         {' '.join(out_of_sample.note.split())}"] if out_of_sample is not None else []),
        f"Account:           {research.account.starting_balance} {research.account.currency}, "
        f"risk {research.account.risk_per_trade_percent}% per trade",
        f"Instrument specs:  verification_status={spec.verification_status}, source={spec.specification_source}",
        f"Costs:             spread {spec.spread.model} ({spec.spread.source_category}), slippage {spec.slippage.points} pts "
        f"({spec.slippage.source_category}), commission {spec.commission.type} {spec.commission.amount} "
        f"({spec.commission.source_category}), swap {spec.swap.method} ({spec.swap.source_category})",
        "",
        "VERDICT REASONS",
        *[f"  - {r}" for r in reasons],
        "",
        "CRITERIA (fixed in config/research.yaml before testing)",
        *[f"  [{'PASS' if c['passed'] else 'FAIL'}] {c['criterion']:32} required {_fmt(c['required']):>12}   actual {_fmt(c['actual'])}"
          for c in checks],
        "",
        f"Uncertainty: 95% bootstrap interval for expectancy (R): {_fmt(ci[0])} .. {_fmt(ci[1])} "
        f"({BOOTSTRAP_SAMPLES} resamples, seed {BOOTSTRAP_SEED})",
        "",
        "RUNS (each recorded as its own experiment)",
        f"  {'run':42} {'trades':>6} {'net':>12} {'PF':>8} {'exp R':>8} {'maxDD%':>8}",
    ]
    for r in runs:
        m = r["metrics"]
        lines.append(f"  {r['label'][:42]:42} {m.get('trades', 0):>6} {_fmt(m.get('net_profit')):>12} "
                     f"{_fmt(m.get('profit_factor')):>8} {_fmt(m.get('expectancy_r')):>8} {_fmt(m.get('max_drawdown_percent')):>8}"
                     + (f"   ERROR: {r['error']}" if r.get("error") else ""))
    if not holdout and out_of_sample is None:
        lines += ["", f"Walk-forward stability: {summary['walk_forward_positive_folds']} of {summary['walk_forward_folds']} "
                      "folds had positive expectancy.",
                  "Parameter sensitivity: " + ("reported above; values were NOT chosen by performance."
                                               if any(r["group"] == "parameter_sensitivity" for r in runs) else "not run (no parameter grid given).")]
    weaknesses = WEAKNESSES if out_of_sample is None else [
        w for w in WEAKNESSES if not w.startswith("Walk-forward")] + OUT_OF_SAMPLE_WEAKNESSES
    lines += ["", "WEAKNESSES AND LIMITATIONS", *[f"  - {w}" for w in weaknesses], ""]
    text = "\n".join(lines)

    ctx.report_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{'final_holdout' if holdout else 'out_of_sample' if out_of_sample is not None else 'validation'}_{summary_id}"
    text_path = ctx.report_dir / f"{stem}.txt"
    html_path = ctx.report_dir / f"{stem}.html"
    text_path.write_text(text, encoding="utf-8")
    colour = {"PASS": "#1b7f3b", "FAIL": "#b00020", "INCONCLUSIVE": "#8a6d00", "INVALID": "#555"}[verdict]
    html_path.write_text(
        f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>MarketLab {stem}</title></head>"
        f"<body style='font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto'>"
        f"<h1 style='background:{colour};color:white;padding:.5rem'>Verdict: {verdict}</h1>"
        f"<pre style='white-space:pre-wrap'>{html.escape(text)}</pre></body></html>",
        encoding="utf-8",
    )
    return text_path, html_path
