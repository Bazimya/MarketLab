"""The extra out-of-sample check: frozen strategies on older data none of them was built or validated on.

What it does
------------
The plan is fixed in config/research.yaml (`out_of_sample_checks`) BEFORE anything runs. For one approved
strategy named in the plan it runs the strategy's frozen default settings on the plan's evaluated days, once
per cost level in the plan (base costs, spread x1.5, spread x2), and judges the base-cost run against the SAME
fixed acceptance criteria as validation. Every run is recorded in the experiment database like any other.

What it never does
------------------
- It never changes a strategy, its settings or the acceptance criteria.
- It never touches the final holdout (the plan's validator and the backtest runner both refuse that).
- It runs a check once per strategy and dataset: a completed check is never re-run to get another answer.
- A PASS is extra historical evidence only. A FAIL counts against the strategy.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from marketlab.config import OutOfSampleCheck, config_hash
from marketlab.research.validation import (
    StrategyUnderTest,
    ValidationContext,
    ValidationNotReadyError,
    ValidationOutcome,
    _Runner,
    _scenario,
    _write_reports,
    bootstrap_ci,
    check_criteria,
    readiness_problems,
)
from marketlab.timeutils import parse_server_timezone, utc_to_server

SUMMARY_NOTE = "Out-of-sample check summary"
VALIDATION_STATUS = "Out-of-sample check (holdout untouched)"


def strategy_label(strategy: StrategyUnderTest) -> str:
    return f"{strategy.name} v{strategy.version}"


def find_check(checks: list[OutOfSampleCheck], name: Optional[str] = None) -> OutOfSampleCheck:
    """The plan to run: the one named, or the only one there is."""
    if name is not None:
        for check in checks:
            if check.name == name:
                return check
        raise ValueError(f"no out-of-sample check named '{name}' in config/research.yaml")
    if len(checks) != 1:
        raise ValueError(f"{len(checks)} out-of-sample checks are configured; name the one to run")
    return checks[0]


def _summary_note(check: OutOfSampleCheck) -> str:
    return f"{SUMMARY_NOTE} '{check.name}'"


def already_run(check: OutOfSampleCheck, strategy: StrategyUnderTest, ctx: ValidationContext) -> Optional[str]:
    """The id of a completed run of this check for this strategy on this dataset, if there is one."""
    for record in ctx.registry.list_experiments():
        if (record.get("status") == "completed" and record.get("dataset_id") == ctx.dataset_id
                and record.get("strategy_name") == strategy.name and record.get("strategy_version") == strategy.version
                and (record.get("notes") or "").strip() == _summary_note(check)):
            return record["experiment_id"]
    return None


def check_problems(check: OutOfSampleCheck, strategy: StrategyUnderTest, ctx: ValidationContext) -> list[str]:
    """Every reason this check may not run now. Empty = it may run."""
    problems = list(readiness_problems(ctx.config, ctx.symbol))
    if check.status != "fixed":
        problems.append(f"the plan '{check.name}' is not fixed")
    if ctx.dataset_id != check.dataset_id:
        problems.append(f"the plan names dataset {check.dataset_id}, not {ctx.dataset_id}")
    if strategy_label(strategy) not in check.strategies:
        problems.append(f"{strategy_label(strategy)} is not one of the strategies the plan names: "
                        + ", ".join(check.strategies))
    if not strategy.approved or strategy.experimental:
        problems.append(f"{strategy_label(strategy)} is not an approved strategy version; the check is for frozen, "
                        "approved strategies only")
    done = already_run(check, strategy, ctx)
    if done:
        problems.append(f"this check already ran for {strategy_label(strategy)} on this dataset (experiment {done}); "
                        "it is not re-run")
    return problems


def _bars_from_warmup(check: OutOfSampleCheck, ctx: ValidationContext):
    """Only bars on or after the plan's warm-up date (server time, as the import cut was) may be used."""
    clock = parse_server_timezone(ctx.config.sessions.broker_server_timezone)  # type: ignore[arg-type]
    server_dates = utc_to_server(ctx.bars["time_utc"], clock).dt.date
    return ctx.bars[(server_dates >= check.warmup_from).to_numpy()].reset_index(drop=True)


def run_out_of_sample_check(check: OutOfSampleCheck, strategy: StrategyUnderTest,
                            ctx: ValidationContext) -> ValidationOutcome:
    problems = check_problems(check, strategy, ctx)
    if problems:
        raise ValidationNotReadyError("the out-of-sample check can't run:\n  - " + "\n  - ".join(problems))
    criteria = ctx.config.research.acceptance_criteria
    window = check.evaluate
    run_ctx = ValidationContext(bars=_bars_from_warmup(check, ctx), timeframe=ctx.timeframe, dataset_id=ctx.dataset_id,
                                dataset_hash=ctx.dataset_hash, config=ctx.config, registry=ctx.registry,
                                report_dir=ctx.report_dir, symbol=ctx.symbol,
                                data_info={**ctx.data_info, "warmup_from_server_date": str(check.warmup_from)})
    summary_id = ctx.registry.start_experiment(
        strategy_name=strategy.name, strategy_version=strategy.version, dataset_id=ctx.dataset_id,
        dataset_hash=ctx.dataset_hash, config_hash=config_hash(ctx.config),
        date_range_start=window.start, date_range_end=window.end, timeframes=[ctx.timeframe],  # type: ignore[arg-type]
        cost_assumptions={"spread_multipliers": list(check.spread_multipliers), "out_of_sample_check": check.name},
        notes=_summary_note(check),
    )
    try:
        runner = _Runner(strategy, run_ctx, summary_id)
        by_multiplier: dict[float, dict[str, Any]] = {}
        multipliers = sorted(set(check.spread_multipliers) | (
            {criteria.must_pass_at_spread_multiplier} if criteria.must_pass_at_spread_multiplier else set()))
        for m in multipliers:
            by_multiplier[m] = {**runner.run(f"out-of-sample, {_scenario(m).name}", window, _scenario(m)),  # type: ignore[arg-type]
                                "group": "out_of_sample"}
        runs = [by_multiplier[m] for m in multipliers]
        headline = by_multiplier[1.0]
        ci = bootstrap_ci(headline["r_multiples"])
        stress = (by_multiplier[criteria.must_pass_at_spread_multiplier]["metrics"]
                  if criteria.must_pass_at_spread_multiplier else None)
        verdict, checks, reasons = check_criteria(headline["metrics"], criteria, ci[0], stress,
                                                  strategy.approved, runner.failed)
        reasons = reasons + ["out-of-sample check: " + (
            "extra historical evidence only, on data the strategy was never built or validated on"
            if verdict == "PASS" else "this counts against the strategy" if verdict == "FAIL"
            else "not enough evidence either way")]
        summary = {
            "verdict": verdict, "reasons": reasons, "checks": checks,
            "check": check.name, "evaluated": f"{window.start}..{window.end}",
            "warmup_from_server_date": str(check.warmup_from),
            "headline": {k: headline["metrics"].get(k) for k in
                         ("trades", "net_profit", "profit_factor", "expectancy_r", "max_drawdown_percent", "win_rate")},
            "expectancy_r_95ci": ci,
            "cost_sensitivity": [{"spread_multiplier": m, **{k: by_multiplier[m]["metrics"].get(k) for k in
                                  ("trades", "net_profit", "profit_factor", "expectancy_r", "max_drawdown_percent")}}
                                 for m in multipliers],
            "failed_runs": runner.failed,
            "component_experiments": [r.get("experiment_id") for r in runs if r.get("experiment_id")],
            "data_info": run_ctx.data_info,
        }
    except Exception as exc:
        ctx.registry.finish_experiment(summary_id, status="failed", notes=f"{_summary_note(check)}\nFAILED: {exc!r}")
        raise
    ctx.registry.finish_experiment(summary_id, status="completed", trade_count=int(summary["headline"]["trades"] or 0),
                                   metrics=json.loads(json.dumps(summary, default=str)),
                                   validation_status=VALIDATION_STATUS, verdict=verdict)
    text, page = _write_reports(run_ctx, summary_id, strategy, verdict, checks, reasons, runs, summary, ci,
                                holdout=False, out_of_sample=check)
    return ValidationOutcome(summary_id, verdict, checks, reasons, runs, summary, text, page)
