"""The continuous research engine: plans hypotheses, tests them, learns from failures, decides what is next.

What this file does
-------------------
One research CYCLE (`run_cycle`, started by the server's timer, or `python -m marketlab research-cycle`):

1. Recover jobs whose worker died (recorded as abandoned, then retried).
2. Plan: keep a few new hypotheses queued from the coverage plan (every family x session x trend filter x
   target, then wider stops), and queue validations for candidates that passed screening, best first, within
   the fixed validation budget.
3. Run jobs until the cycle's job or time limit, highest priority first:
     learning refinements > new hypotheses > validations (validations wait until no screening is queued, so the
     limited validation budget goes to the strongest screened candidates, not the first ones).
4. Record what it did in the activity history.

The research stages (config/research.yaml, automated_research; owner decision 2026-12-26, strict option):
  Stage 1  SCREENING on older data (2020-05 to 2025-04), base costs and 1.5x spread, five time windows.
           Passing is NOT evidence of an edge: hundreds of candidates are screened, so some pass by luck.
  Stage 2  VALIDATION on the validation period with the fixed acceptance criteria, cost stress, AND a
           multiple-testing bar: the average result per trade must be so strong (one-sided z >= 3.09 for a
           budget of 50) that, across the whole budget, the chance of any lucky pass stays at or below 5%.
  Stage 3  FORWARD TEST on live data recorded after the candidate was frozen. Only after passing it can a
           candidate be offered to the owner for approval. (Candidates that reach it wait; see DECISIONS.)

Learning: when a candidate fails screening but clearly lost in one market condition (low or high volatility,
with or against the daily trend) and did better elsewhere, ONE refined child that skips that condition is
screened (at most one level deep). The parent's numbers are the REASON for the question, not evidence: the
child's screening is in-sample for that change; only validation judges it.

What this file never does: change MLH-1/2/3, read the final holdout (every run goes through run_experiment's
holdout guard, and the bars are cut before the holdout begins), read live trading results, or place orders.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd

from marketlab.backtest.engine import BacktestSettings
from marketlab.backtest.runner import run_experiment
from marketlab.config import MarketLabConfig, Period, config_hash
from marketlab.instruments.costs import CostModel, CostScenario
from marketlab.instruments.model import InstrumentModel
from marketlab.research import conditions
from marketlab.research.queue import Job, ResearchQueue
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.validation import bootstrap_ci, check_criteria, slice_for_window, walk_forward_windows
from marketlab.strategies import templates as T
from marketlab.timeutils import parse_server_timezone

VERSION = "1"                       # every candidate is version 1 of itself; a different rule = a new candidate
PRIORITY_REFINEMENT = 210
PRIORITY_COVERAGE = 200
PRIORITY_VALIDATION = 100
SUMMARY_NOTE = "Automated research summary"

# The coverage plan (template version 1). Round 1 uses a 2 x ATR stop, round 2 the 1 and 3 x ATR stops.
COVERAGE_PARAMS: dict[str, list[dict[str, Any]]] = {
    "breakout": [{"lookback_bars": 16}, {"lookback_bars": 96}],
    "range_breakout": [{}],
    "pullback": [{"average_bars": 20}, {"average_bars": 50}],
    "reversal": [{}],
    "momentum": [{"lookback_bars": 4, "threshold_atr": 1.5}, {"lookback_bars": 16, "threshold_atr": 1.5}],
}
COVERAGE_TARGETS = [0.5, 1.0, 2.0]
COVERAGE_STOP_ROUNDS = [[2.0], [1.0, 3.0]]


class EngineNotReady(Exception):
    """The fixed plan is missing or the research can't start."""


# --- the coverage plan -----------------------------------------------------------------------------------------


def coverage_specs() -> list[dict[str, Any]]:
    """Every hypothesis of the coverage plan, in the order they are tried: round by round, families interleaved."""
    ordered: list[dict[str, Any]] = []
    for stops in COVERAGE_STOP_ROUNDS:
        per_family: list[list[dict[str, Any]]] = []
        for family in T.FAMILIES:
            sessions = ["london", "new_york"] if family == "range_breakout" else list(T.SESSIONS)
            trends = ["with"] if family == "pullback" else list(T.TREND_FILTERS)
            specs = []
            for params in COVERAGE_PARAMS[family]:
                for session in sessions:
                    for trend in trends:
                        for target in COVERAGE_TARGETS:
                            for stop in stops:
                                specs.append(T.check_spec({
                                    "template_version": T.TEMPLATE_VERSION, "family": family, "params": params,
                                    "session": session, "trend_filter": trend, "volatility_filter": "any",
                                    "stop_atr": stop, "target_r": target}))
            per_family.append(specs)
        for i in range(max(len(s) for s in per_family)):
            ordered.extend(s[i] for s in per_family if i < len(s))
    return ordered


def _fields(spec: dict[str, Any]) -> dict[str, Any]:
    s = T.check_spec(spec)
    flat = {f"param {k.replace('_', ' ')}": v for k, v in s["params"].items()}
    return {"family": s["family"], **flat, "session": s["session"], "trend filter": s["trend_filter"],
            "volatility filter": s["volatility_filter"], "stop": f"{s['stop_atr']:g} ATR", "target": f"{s['target_r']:g}R"}


def difference_text(spec: dict[str, Any], existing: list[dict[str, Any]]) -> str:
    """What makes this hypothesis different from the closest one already recorded."""
    mine = _fields(spec)
    best: Optional[tuple[int, dict[str, Any], list[str]]] = None
    for other in existing:
        theirs = _fields(other["spec"])
        if theirs["family"] != mine["family"]:
            continue
        diffs = [f"{k} {theirs.get(k, '-')} -> {v}" for k, v in mine.items() if theirs.get(k) != v]
        if best is None or len(diffs) < best[0]:
            best = (len(diffs), other, diffs)
    if best is None:
        return f"The first {T.FAMILY_TEXT[mine['family']].lower()} hypothesis: no candidate of this family was tested before."
    return f"Closest earlier candidate: {best[1]['candidate_id']}. Differs only in: " + "; ".join(best[2]) + "."


# --- judging ---------------------------------------------------------------------------------------------------


def z_score(r: list[float]) -> Optional[float]:
    """One-sided test statistic for 'the average result per trade is above zero': mean / (sd / sqrt(n))."""
    data = np.asarray([v for v in r if v is not None and np.isfinite(v)], dtype=float)
    if len(data) < 2:
        return None
    sd = float(data.std(ddof=1))
    if sd == 0:
        return None                      # every trade identical: no spread to test against
    return float(data.mean() / (sd / np.sqrt(len(data))))


def required_z(family_alpha: float, budget: int) -> float:
    """Bonferroni: each of `budget` tests at alpha / budget keeps the chance of any lucky pass <= alpha."""
    return float(NormalDist().inv_cdf(1 - family_alpha / budget))


def window_results(trades: pd.DataFrame, period: Period, windows: int) -> list[dict[str, Any]]:
    """The screening period cut into equal time windows; per window, trades and average R (by entry time)."""
    out = []
    times = pd.to_datetime(trades["entry_time"], utc=True) if not trades.empty else pd.Series(dtype="datetime64[ns, UTC]")
    for w in walk_forward_windows(period, windows):
        start = pd.Timestamp(w.start, tz="UTC")
        end = pd.Timestamp(w.end, tz="UTC") + pd.Timedelta(days=1)
        r = trades.loc[(times >= start) & (times < end), "r_multiple"].astype(float) if not trades.empty else pd.Series(dtype=float)
        out.append({"window": f"{w.start}..{w.end}", "trades": int(len(r)),
                    "expectancy_r": float(r.mean()) if len(r) else None})
    return out


def judge_screening(base: dict[str, Any], stress: dict[str, Any], windows: list[dict[str, Any]], rule) -> tuple[str, list[dict[str, Any]]]:
    """Stage 1 verdict from recorded numbers: PASS / FAIL / INCONCLUSIVE (too few trades)."""
    checks = []

    def add(name: str, required: Any, actual: Any, passed: bool) -> None:
        checks.append({"criterion": name, "required": required, "actual": actual, "passed": bool(passed)})

    trades = int(base.get("trades") or 0)
    pf, exp, dd = base.get("profit_factor"), base.get("expectancy_r"), base.get("max_drawdown_percent")
    positive = sum(1 for w in windows if (w["expectancy_r"] or 0) > 0)
    s_exp = stress.get("expectancy_r")
    add("min_trades", rule.min_trades, trades, trades >= rule.min_trades)
    add("min_profit_factor", rule.min_profit_factor, pf, pf is not None and pf >= rule.min_profit_factor)
    add("min_expectancy_r", rule.min_expectancy_r, exp, exp is not None and exp >= rule.min_expectancy_r)
    add("max_drawdown_percent", rule.max_drawdown_percent, dd, dd is not None and dd <= rule.max_drawdown_percent)
    add("positive_windows", f"{rule.min_positive_windows} of {rule.consistency_windows}", positive,
        positive >= rule.min_positive_windows)
    add(f"expectancy_above_zero_at_{rule.stress_spread_multiplier:g}x_spread", "> 0", s_exp, s_exp is not None and s_exp > 0)
    if trades < rule.min_trades:
        return "INCONCLUSIVE", checks
    return ("PASS" if all(c["passed"] for c in checks) else "FAIL"), checks


def judge_validation(criteria_verdict: str, criteria_checks: list[dict[str, Any]], z: Optional[float], need: float,
                     stress_expectancy: dict[float, Optional[float]]) -> tuple[str, list[dict[str, Any]]]:
    """Stage 2 verdict: the fixed acceptance criteria, PLUS the multiple-testing bar, PLUS cost stress."""
    checks = list(criteria_checks)
    checks.append({"criterion": "multiple_testing_z", "required": round(need, 2), "actual": z,
                   "passed": z is not None and z >= need})
    for m, s_exp in stress_expectancy.items():
        checks.append({"criterion": f"expectancy_above_zero_at_{m:g}x_spread", "required": "> 0", "actual": s_exp,
                       "passed": s_exp is not None and s_exp > 0})
    if criteria_verdict == "INCONCLUSIVE":
        return "INCONCLUSIVE", checks
    if criteria_verdict != "PASS":
        return "FAIL", checks
    return ("PASS" if all(c["passed"] for c in checks) else "FAIL"), checks


# --- running one candidate on one window -----------------------------------------------------------------------


@dataclass
class EngineContext:
    config: MarketLabConfig
    registry: ExperimentRegistry
    queue: ResearchQueue
    report_dir: Path
    load_bars: Callable[[], Any]            # returns a ResearchDataset; called only when there is work
    symbol: str = "XAUUSD"
    worker: str = field(default_factory=lambda: f"{os.uname().nodename}:{os.getpid()}")
    _dataset: Any = None

    @property
    def plan(self):
        auto = self.config.research.automated_research
        if auto is None:
            raise EngineNotReady("config/research.yaml has no automated_research plan")
        return auto

    def dataset(self):
        if self._dataset is None:
            ds = self.load_bars()
            if ds.dataset_id != self.plan.dataset_id:
                raise EngineNotReady(f"the plan names dataset {self.plan.dataset_id}, got {ds.dataset_id}")
            # Nothing on or after the final holdout's first day is even handed to a strategy.
            hold = self.config.research.periods.holdout
            cut = pd.Timestamp(hold.start, tz="UTC")
            ds.bars = ds.bars[(ds.bars["time_utc"] >= pd.Timestamp(self.plan.warmup_from, tz="UTC"))
                              & (ds.bars["time_utc"] < cut)].reset_index(drop=True)
            self._dataset = ds
        return self._dataset


def _scenario(multiplier: float) -> CostScenario:
    return CostScenario("base costs" if multiplier == 1.0 else f"spread x{multiplier:g}", spread_multiplier=multiplier)


def _run(ctx: EngineContext, cid: str, spec: dict[str, Any], window: Period, multiplier: float, summary_id: str,
         stage: str) -> dict[str, Any]:
    cfg = ctx.config
    ds = ctx.dataset()
    spec_cfg = cfg.instruments.instruments[ctx.symbol]
    instrument = InstrumentModel.from_spec(spec_cfg)
    clock = parse_server_timezone(cfg.sessions.broker_server_timezone)  # type: ignore[arg-type]
    scenario = _scenario(multiplier)
    bars, start, end_exclusive = slice_for_window(ds.bars, window, T.WARMUP_BARS)
    if bars.empty:
        raise ValueError(f"no bars in {window.start}..{window.end}")
    proposals = [p for p in T.generate(bars.copy(), spec, cid) if start <= p.signal_time < end_exclusive]
    outcome = run_experiment(
        bars=bars, proposals=proposals, strategy_name=cid, strategy_version=VERSION, dataset_id=ds.dataset_id,
        dataset_hash=ds.sha256, config_hash=config_hash(cfg), instrument=instrument,
        costs=CostModel(spec_cfg, instrument, clock, scenario),
        settings=BacktestSettings(timeframe=T.TIMEFRAME, starting_balance=cfg.research.account.starting_balance,  # type: ignore[arg-type]
                                  risk_per_trade_percent=cfg.research.account.risk_per_trade_percent),  # type: ignore[arg-type]
        periods=cfg.research.periods, registry=ctx.registry, report_dir=ctx.report_dir / f"research_{summary_id}",
        sessions=cfg.sessions, min_trades=cfg.research.acceptance_criteria.min_trades,
        data_info={**ds.data_info, "evaluated_window": f"{window.start}..{window.end}", "candidate": cid,
                   "spec": spec},
        notes=f"Automated research {stage}, {scenario.name} (validation summary {summary_id})",
    )
    return {"experiment_id": outcome.experiment_id, "metrics": outcome.metrics, "trades": outcome.result.trades,
            "bars": bars, "scenario": scenario.name}


def _headline(metrics: dict[str, Any]) -> dict[str, Any]:
    keys = ("trades", "win_rate", "net_profit", "profit_factor", "expectancy_r", "average_win", "average_loss",
            "max_drawdown_percent")
    return {k: metrics.get(k) for k in keys}


def _start_summary(ctx: EngineContext, cid: str, stage: str, window: Period, multipliers: list[float]) -> str:
    ds = ctx.dataset()
    return ctx.registry.start_experiment(
        strategy_name=cid, strategy_version=VERSION, dataset_id=ds.dataset_id, dataset_hash=ds.sha256,
        config_hash=config_hash(ctx.config), date_range_start=window.start, date_range_end=window.end,  # type: ignore[arg-type]
        timeframes=[T.TIMEFRAME], cost_assumptions={"spread_multipliers": multipliers},
        notes=f"{SUMMARY_NOTE} '{cid}' {stage}")


def screen(ctx: EngineContext, candidate: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Stage 1. Returns (result, summary experiment id). The summary is recorded even if a run crashes."""
    plan, cid, spec = ctx.plan, candidate["candidate_id"], candidate["spec"]
    rule = plan.screening_rule
    summary_id = _start_summary(ctx, cid, "screening", plan.screening, [1.0, rule.stress_spread_multiplier])
    try:
        base = _run(ctx, cid, spec, plan.screening, 1.0, summary_id, "screening")
        stress = _run(ctx, cid, spec, plan.screening, rule.stress_spread_multiplier, summary_id, "screening")
        windows = window_results(base["trades"], plan.screening, rule.consistency_windows)
        verdict, checks = judge_screening(base["metrics"], stress["metrics"], windows, rule)
        r = [] if base["trades"].empty else base["trades"]["r_multiple"].astype(float).tolist()
        result = {"stage": "screening", "verdict": verdict, "passed": verdict == "PASS", "checks": checks,
                  "headline": _headline(base["metrics"]), "stress": _headline(stress["metrics"]),
                  "windows": windows, "z": z_score(r), "expectancy_r_95ci": bootstrap_ci(r),
                  "component_experiments": [base["experiment_id"], stress["experiment_id"]]}
        result["refinement"] = None
        if not result["passed"]:
            try:                       # a problem in the learning step must not undo a correct screening result
                result["refinement"] = refine(ctx, candidate, base["trades"], base["bars"])
            except Exception as exc:
                result["refinement_error"] = f"{type(exc).__name__}: {exc}"
                ctx.queue.log("failed", f"learning step after {cid} failed: {type(exc).__name__}: {exc}",
                              {"candidate": cid})
    except Exception as exc:
        ctx.registry.finish_experiment(summary_id, status="failed", notes=f"{SUMMARY_NOTE} '{cid}' screening\nFAILED: {exc!r}")
        raise
    ctx.registry.finish_experiment(
        summary_id, status="completed", trade_count=int(result["headline"]["trades"] or 0),
        metrics=json.loads(json.dumps(result, default=str)), verdict=verdict,
        validation_status="Automated research, stage 1 of 3: screening (not the acceptance criteria; holdout untouched)")
    return result, summary_id


def validate(ctx: EngineContext, candidate: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Stage 2: fixed acceptance criteria + cost stress + the multiple-testing bar, on the validation period."""
    plan, cid, spec = ctx.plan, candidate["candidate_id"], candidate["spec"]
    research = ctx.config.research
    period = research.periods.validation
    multipliers = sorted(set(research.cost_stress.spread_multipliers) | set(plan.validation_stress_multipliers) | {1.0})
    summary_id = _start_summary(ctx, cid, "validation", period, multipliers)
    try:
        runs = {m: _run(ctx, cid, spec, period, m, summary_id, "validation") for m in multipliers}
        base = runs[1.0]
        r = [] if base["trades"].empty else base["trades"]["r_multiple"].astype(float).tolist()
        ci = bootstrap_ci(r)
        crit_verdict, checks, reasons = check_criteria(base["metrics"], research.acceptance_criteria, ci[0], None,
                                                       True, [])
        need = required_z(plan.multiple_testing.family_alpha, plan.multiple_testing.validation_budget)
        z = z_score(r)
        verdict, checks = judge_validation(crit_verdict, checks, z, need,
                                           {m: runs[m]["metrics"].get("expectancy_r") for m in plan.validation_stress_multipliers})
        failed = [c["criterion"] for c in checks if not c["passed"]]
        result = {"stage": "validation", "verdict": verdict, "passed": verdict == "PASS", "checks": checks,
                  "reasons": reasons if verdict == "INCONCLUSIVE" else (["criteria not met: " + ", ".join(failed)] if failed else
                             ["every stage-2 test met; next: its own forward test on live data (stage 3)"]),
                  "headline": _headline(base["metrics"]), "z": z, "required_z": need, "expectancy_r_95ci": ci,
                  "cost_sensitivity": [{"spread_multiplier": m, **_headline(runs[m]["metrics"])} for m in multipliers],
                  "component_experiments": [runs[m]["experiment_id"] for m in multipliers]}
    except Exception as exc:
        ctx.registry.finish_experiment(summary_id, status="failed", notes=f"{SUMMARY_NOTE} '{cid}' validation\nFAILED: {exc!r}")
        raise
    ctx.registry.finish_experiment(
        summary_id, status="completed", trade_count=int(result["headline"]["trades"] or 0),
        metrics=json.loads(json.dumps(result, default=str)), verdict=verdict,
        validation_status="Automated research, stage 2 of 3: validation with the multiple-testing bar (holdout untouched)")
    return result, summary_id


# --- learning --------------------------------------------------------------------------------------------------


def refinement_for(spec: dict[str, Any], labelled: pd.DataFrame, min_trades: int) -> Optional[dict[str, Any]]:
    """The one condition worth skipping, or None. Pure function of the parent's (screening) trades."""
    s = T.check_spec(spec)
    r = labelled["r_multiple"].astype(float)
    # (trades the change would drop, trades it would keep, the change, words). The kept set is exactly what the
    # child's filter keeps: a volatility filter keeps days without enough history; a trend filter does not.
    options = []
    if s["volatility_filter"] == "any":
        for label, filt, words in (("Low volatility", "exclude_low", "low-volatility days"),
                                   ("High volatility", "exclude_high", "high-volatility days")):
            bad = labelled["volatility"] == label
            options.append((bad, ~bad, {"volatility_filter": filt}, words))
    if s["trend_filter"] == "none":
        against = labelled["trend_alignment"].str.startswith("Against")
        with_ = labelled["trend_alignment"].str.startswith("With")
        options.append((against, with_, {"trend_filter": "with"}, "trades against the daily trend"))
        options.append((with_, against, {"trend_filter": "against"}, "trades with the daily trend"))
    best = None
    for bad, keep, change, words in options:
        bad_r, rest_r = r[bad], r[keep]
        if len(bad_r) < min_trades or len(rest_r) < min_trades or not (bad_r.mean() < 0 < rest_r.mean()):
            continue
        gain = float(rest_r.sum() - r.sum())
        if best is None or gain > best["gain"]:
            best = {"change": change, "words": words, "gain": gain, "bad_trades": int(len(bad_r)),
                    "bad_mean": float(bad_r.mean()), "rest_trades": int(len(rest_r)), "rest_mean": float(rest_r.mean())}
    return best


def refine(ctx: EngineContext, candidate: dict[str, Any], trades: pd.DataFrame, bars: pd.DataFrame) -> Optional[str]:
    """Learning step after a failed screening: maybe queue ONE child that skips the losing condition."""
    rule = ctx.plan.refinement
    if candidate["depth"] >= rule.max_depth or len(trades) < rule.min_parent_trades:
        return None
    labelled = conditions.label_entry_conditions(trades, bars)
    best = refinement_for(candidate["spec"], labelled, rule.min_condition_trades)
    if best is None:
        return None
    child_spec = T.check_spec({**candidate["spec"], **best["change"]})
    cid = candidate["candidate_id"]
    question = (f"{cid} lost on {best['words']}: {best['bad_trades']} trades averaged {best['bad_mean']:+.3f}R, while "
                f"its other {best['rest_trades']} averaged {best['rest_mean']:+.3f}R (screening data). Does skipping "
                f"{best['words']} give an edge? This reason was found on the screening data, so only validation can "
                f"judge it.")
    child = ctx.queue.add_candidate(family=child_spec["family"], spec=child_spec, spec_hash=T.spec_hash(child_spec),
                                    origin="refinement", parent_id=cid, question=question,
                                    difference=f"Same rules as {cid}, plus: skip {best['words']}.")
    if child is None:
        return None              # those exact rules were already a candidate
    ctx.queue.enqueue("screen", child["candidate_id"], PRIORITY_REFINEMENT, f"learning: refinement of {cid}")
    ctx.queue.log("learning", f"{cid} lost on {best['words']} and did better elsewhere: queued {child['candidate_id']} "
                              f"to test skipping them.", {"parent": cid, "child": child["candidate_id"], **best})
    return child["candidate_id"]


# --- planning --------------------------------------------------------------------------------------------------


def budget_used(queue: ResearchQueue, max_attempts: int) -> int:
    """Validation slots spent: every validation job ever queued, except ones that crashed every attempt."""
    return sum(1 for j in queue.jobs(max_attempts) if j.kind == "validate" and j.state != "gave up")


def plan(ctx: EngineContext) -> dict[str, int]:
    q, auto = ctx.queue, ctx.plan
    jobs = q.jobs(auto.schedule.max_attempts)
    queued_screens = sum(1 for j in jobs if j.kind == "screen" and j.state in ("queued", "running"))
    added = {"hypotheses": 0, "validations": 0}

    # 1. new hypotheses from the coverage plan, in its fixed order
    if queued_screens < auto.schedule.queued_screens:
        known = q.known_hashes()
        existing = q.list_candidates()
        for spec in coverage_specs():
            if queued_screens >= auto.schedule.queued_screens:
                break
            h = T.spec_hash(spec)
            if h in known:
                continue
            c = q.add_candidate(family=spec["family"], spec=spec, spec_hash=h, origin="coverage",
                                question=f"Does this {T.FAMILY_TEXT[spec['family']].lower()} hypothesis have an edge "
                                         f"after costs? ({T.short_name(spec)})",
                                difference=difference_text(spec, existing))
            if c is None:
                continue
            existing.append(c)
            known.add(h)
            q.enqueue("screen", c["candidate_id"], PRIORITY_COVERAGE, "coverage plan: next untested hypothesis")
            queued_screens += 1
            added["hypotheses"] += 1

    # 2. validations, only when no screening waits, best screening result first, within the budget
    if queued_screens == 0:
        results = q.job_results()
        has_validation = {j.candidate_id for j in jobs if j.kind == "validate"}
        passed = []
        for j in jobs:
            res = results.get(j.job_id)
            if j.kind == "screen" and res and (res["result"] or {}).get("passed") and j.candidate_id not in has_validation:
                passed.append(((res["result"] or {}).get("z") or 0.0, j.candidate_id))
        left = auto.multiple_testing.validation_budget - budget_used(q, auto.schedule.max_attempts)
        noted = {(a["details"] or {}).get("candidate") for a in q.activity() if a["kind"] == "budget"}
        for z, cid in sorted(passed, key=lambda x: (-x[0], x[1])):
            if left <= 0:
                if cid in noted:
                    continue
                q.log("budget", f"{cid} passed screening, but the validation budget "
                                f"({auto.multiple_testing.validation_budget}) is used up: it can't be judged on this "
                                "validation period.", {"candidate": cid})
                continue
            q.enqueue("validate", cid, PRIORITY_VALIDATION, f"passed screening (z = {z:.2f}); best screened first")
            left -= 1
            added["validations"] += 1
    if not any(added.values()) and queued_screens == 0 and not any(
            j.state in ("queued", "running") for j in q.jobs(auto.schedule.max_attempts)):
        idles = [a for a in q.activity() if a["kind"] == "idle"]
        last_work = max((e["occurred_at"] for e in q.events()), default="")
        if not idles or idles[0]["occurred_at"] < last_work:      # say it once, again only after new work
            q.log("idle", "Every hypothesis in the coverage plan (template version 1) and every refinement has been "
                          "tested. New research needs new building blocks (a new template version) or new data.")
    return added


def context_for(config: MarketLabConfig, db_path: Path, data_root: Path, report_dir: Path) -> EngineContext:
    """The engine wired to the real experiment database and datasets (command line and server timer)."""
    from marketlab.research.datasets import load_research_dataset

    if config.research.automated_research is None:
        raise EngineNotReady("config/research.yaml has no automated_research plan")
    dataset_id = config.research.automated_research.dataset_id
    return EngineContext(config, ExperimentRegistry(db_path), ResearchQueue(db_path), Path(report_dir),
                         lambda: load_research_dataset(dataset_id, Path(data_root)))


# --- the cycle -------------------------------------------------------------------------------------------------


@dataclass
class CycleReport:
    ran: list[dict[str, Any]]
    recovered: list[int]
    planned: dict[str, int]
    stopped_because: str


def _run_job(ctx: EngineContext, job: Job) -> dict[str, Any]:
    candidate = ctx.queue.get_candidate(job.candidate_id)
    try:
        result, summary_id = (screen if job.kind == "screen" else validate)(ctx, candidate)
    except Exception as exc:
        ctx.queue.fail(job.job_id, ctx.worker, f"{type(exc).__name__}: {exc}")
        ctx.queue.log("failed", f"{job.kind} of {job.candidate_id} failed: {type(exc).__name__}: {exc}",
                      {"job": job.job_id})
        return {"job": job.job_id, "kind": job.kind, "candidate": job.candidate_id, "verdict": "job failed"}
    ctx.queue.finish(job.job_id, ctx.worker, result, summary_id, message=result["verdict"])
    word = {"screen": "screening", "validate": "validation"}[job.kind]
    h = result["headline"]
    ctx.queue.log(word, f"{job.candidate_id} {word}: {result['verdict']} ({h.get('trades')} trades, profit factor "
                        f"{_fmt(h.get('profit_factor'))}, {_fmt(h.get('expectancy_r'), '+.3f')}R per trade, win rate "
                        f"{_fmt(h.get('win_rate'), '.0%')}).", {"job": job.job_id, "summary": summary_id})
    return {"job": job.job_id, "kind": job.kind, "candidate": job.candidate_id, "verdict": result["verdict"]}


def _fmt(value: Any, spec: str = ".2f") -> str:
    return "n/a" if value is None else format(value, spec)


def run_cycle(ctx: EngineContext, lock_path: Optional[Path] = None) -> CycleReport:
    auto = ctx.plan
    lock_path = lock_path or ctx.queue.db_path.with_name("research-cycle.lock")
    with open(lock_path, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return CycleReport([], [], {}, "another research cycle is still running")
        started = time.monotonic()
        recovered = ctx.queue.recover_stale(auto.schedule.stale_job_minutes, ctx.worker)
        planned = plan(ctx)
        ran: list[dict[str, Any]] = []
        stopped = "nothing left to run"
        while True:
            if len(ran) >= auto.schedule.max_jobs_per_cycle:
                stopped = f"job limit ({auto.schedule.max_jobs_per_cycle}) reached"
                break
            if time.monotonic() - started > auto.schedule.max_minutes_per_cycle * 60:
                stopped = f"time limit ({auto.schedule.max_minutes_per_cycle:g} minutes) reached"
                break
            tried = frozenset(r["job"] for r in ran)     # a job that failed in this cycle is retried next cycle
            job = ctx.queue.claim(ctx.worker, auto.schedule.max_attempts, exclude=tried)
            if job is None:
                more = plan(ctx)
                for k, v in more.items():
                    planned[k] = planned.get(k, 0) + v
                job = ctx.queue.claim(ctx.worker, auto.schedule.max_attempts, exclude=tried)
                if job is None:
                    break
            ran.append(_run_job(ctx, job))
        if ran or recovered or any(planned.values()):
            verdicts: dict[str, int] = {}
            for r in ran:
                verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
            ctx.queue.log("cycle", f"Research cycle: ran {len(ran)} job(s) "
                                   f"({', '.join(f'{v} {k}' for k, v in sorted(verdicts.items())) or 'none'}); queued "
                                   f"{planned.get('hypotheses', 0)} new hypotheses and {planned.get('validations', 0)} "
                                   f"validations; stopped: {stopped}.",
                          {"ran": ran, "recovered": recovered, "planned": planned})
        return CycleReport(ran, recovered, planned, stopped)


# --- what the Research Centre shows --------------------------------------------------------------------------------


STATUS_ORDER = ["Screening now", "Waiting for screening", "Validating now", "Waiting for validation",
                "Passed validation: waiting for its forward test", "Passed screening: validation budget used up",
                "Passed screening: waiting until screening finishes", "Rejected at validation",
                "Too few trades at validation", "Rejected at screening", "Too few trades at screening",
                "Job failed every attempt"]


def candidate_rows(queue: ResearchQueue, max_attempts: int, budget: int) -> list[dict[str, Any]]:
    """One row per candidate with its stage, status and latest numbers, from the stored records only."""
    jobs = queue.jobs(max_attempts)
    results = queue.job_results()
    by_candidate: dict[str, dict[str, Job]] = {}
    for j in jobs:
        by_candidate.setdefault(j.candidate_id, {})[j.kind] = j
    spent = sum(1 for j in jobs if j.kind == "validate" and j.state != "gave up")
    rows = []
    for c in queue.list_candidates():
        js = by_candidate.get(c["candidate_id"], {})
        sj, vj = js.get("screen"), js.get("validate")
        s_res = (results.get(sj.job_id) or {}).get("result") if sj else None
        v_res = (results.get(vj.job_id) or {}).get("result") if vj else None
        status, latest = "Waiting for screening", s_res
        if sj and sj.state == "running":
            status = "Screening now"
        elif sj and sj.state == "gave up":
            status = "Job failed every attempt"
        elif s_res:
            if not s_res.get("passed"):
                status = "Too few trades at screening" if s_res["verdict"] == "INCONCLUSIVE" else "Rejected at screening"
            elif vj is None:
                status = ("Passed screening: validation budget used up" if spent >= budget
                          else "Passed screening: waiting until screening finishes")
            elif vj.state == "running":
                status = "Validating now"
            elif vj.state == "queued":
                status = "Waiting for validation"
            elif vj.state == "gave up":
                status = "Job failed every attempt"
            elif v_res:
                latest = v_res
                status = ("Passed validation: waiting for its forward test" if v_res.get("passed") else
                          "Too few trades at validation" if v_res["verdict"] == "INCONCLUSIVE" else "Rejected at validation")
        h = (latest or {}).get("headline") or {}
        failed = [ch["criterion"] for ch in (latest or {}).get("checks", []) if not ch["passed"]]
        rows.append({"candidate": c["candidate_id"], "status": status, "family": T.FAMILY_TEXT.get(c["family"], c["family"]),
                     "rules": T.short_name(c["spec"]), "origin": c["origin"], "parent": c["parent_id"],
                     "stage": (latest or {}).get("stage"), "verdict": (latest or {}).get("verdict"),
                     "trades": h.get("trades"), "win_rate": h.get("win_rate"), "profit_factor": h.get("profit_factor"),
                     "expectancy_r": h.get("expectancy_r"), "max_drawdown_percent": h.get("max_drawdown_percent"),
                     "net_profit": h.get("net_profit"), "z": (latest or {}).get("z"),
                     "failed_checks": ", ".join(failed), "question": c["question"], "difference": c["difference"],
                     "created_at": c["created_at"], "spec": c["spec"]})
    return rows


def overview(queue: ResearchQueue, max_attempts: int, budget: int, now: Optional[datetime] = None) -> dict[str, Any]:
    """The Research Centre's headline numbers, counted from records (never estimated)."""
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    jobs = queue.jobs(max_attempts)
    events = queue.events()
    rows = candidate_rows(queue, max_attempts, budget)
    count = lambda *statuses: sum(1 for r in rows if r["status"] in statuses)  # noqa: E731
    finished_today = [e for e in events if e["event"] == "finished" and e["occurred_at"][:10] == today]
    return {
        "jobs_running": sum(1 for j in jobs if j.state == "running"),
        "jobs_queued": sum(1 for j in jobs if j.state == "queued"),
        "jobs_finished_today": len(finished_today),
        "jobs_failed_today": sum(1 for e in events if e["event"] in ("failed", "abandoned") and e["occurred_at"][:10] == today),
        "candidates": len(rows),
        "new_today": sum(1 for r in rows if r["created_at"][:10] == today),
        "screened": sum(1 for r in rows if r["stage"]),
        "rejected": count("Rejected at screening", "Too few trades at screening", "Rejected at validation",
                          "Too few trades at validation"),
        "awaiting_validation": count("Waiting for validation", "Validating now", "Passed screening: waiting until screening finishes"),
        "awaiting_forward_test": count("Passed validation: waiting for its forward test"),
        "budget_used": sum(1 for j in jobs if j.kind == "validate" and j.state != "gave up"),
        "budget": budget,
        "last_activity": (queue.activity(1) or [None])[0],
    }
