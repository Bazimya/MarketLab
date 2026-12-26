"""Research Centre page: what the continuous research engine is doing, has found and will try next.

Presentation only. Every number is counted from the recorded jobs, candidates and experiments
(marketlab/research/queue.py and engine.py); nothing here starts research or calculates results.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live.feed import LiveStore, feed_status
from marketlab.research import engine
from marketlab.research.queue import ResearchQueue
from marketlab.strategies import templates as T
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme

STATUS_BADGE = {
    "Screening now": "warning", "Validating now": "warning", "Waiting for screening": "neutral",
    "Waiting for validation": "neutral", "Passed screening: waiting until screening finishes": "neutral",
    "Passed validation: waiting for its forward test": "ok", "Passed screening: validation budget used up": "warning",
    "Rejected at screening": "blocked", "Too few trades at screening": "blocked", "Rejected at validation": "blocked",
    "Too few trades at validation": "blocked", "Job failed every attempt": "blocked",
}
ACTIVITY_TEXT = {"cycle": "Research cycle", "screening": "Screening", "validation": "Validation",
                 "learning": "Learning", "budget": "Budget", "failed": "Job failed", "idle": "Nothing left"}


def _engine_tables_exist(db_path: Path) -> bool:
    """Read-only check, so opening this page never creates anything."""
    if not Path(db_path).exists():
        return False
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'research_jobs'").fetchone() is not None
    finally:
        conn.close()


def _feed(paths: da.Paths) -> tuple[str, str]:
    path = Path(paths.live_dir) / "live.sqlite"
    if not path.exists():
        return "NO FEED", "No data has arrived from MT5 yet."
    status = feed_status(LiveStore(path))
    return status.state, status.message


def _supported(paths: da.Paths) -> Optional[int]:
    try:
        from marketlab.live import scanner
        return sum(1 for s in scanner.standings(paths).values() if s.supported)
    except Exception:
        return None


def _fmt_r(value: Any) -> str:
    return "—" if value is None or pd.isna(value) else f"{value:+.3f}"


def _explainer(plan) -> None:
    need = engine.required_z(plan.multiple_testing.family_alpha, plan.multiple_testing.validation_budget)
    with st.expander("How the research engine works (plain English)"):
        st.markdown(
            f"""
- **A hypothesis** (also called a candidate) is one exact set of trading rules, written down before it is tested: an entry idea
  (breakout, Asian-range breakout, trend pullback, failed-break reversal or momentum), a session, an optional trend or
  volatility filter, a stop and a target. Each gets an id like C0007 and is never changed; different rules make a new candidate.
- **Stage 1, screening:** every candidate is backtested on {plan.screening.start:%b %Y} to {plan.screening.end:%b %Y} with full costs,
  again with the spread {plan.screening_rule.stress_spread_multiplier:g}x wider, and in {plan.screening_rule.consistency_windows} separate time windows. It needs at least
  {plan.screening_rule.min_trades} trades, a profit factor of {plan.screening_rule.min_profit_factor:g} or more, a positive result in
  {plan.screening_rule.min_positive_windows} of {plan.screening_rule.consistency_windows} windows, and more. **Passing screening is not evidence of an edge:**
  many candidates are screened, so some pass by luck.
- **Stage 2, validation:** the best screened candidates are tested on newer data they were never chosen on, against the fixed
  acceptance criteria. Because many candidates are tried, each also needs a **z-score of at least {need:.2f}**: a measure of how
  far its average result per trade is above zero compared with how much results vary. This keeps the chance that *any* of the
  {plan.multiple_testing.validation_budget} budgeted candidates passes by luck at {plan.multiple_testing.family_alpha:.0%} or less.
- **Stage 3, forward test:** a candidate that passes validation must then pass on live prices recorded after its rules were frozen
  (at least {plan.forward_test_min_trades} trades) before it is offered to you for approval. Nothing reaches the live
  opportunities page without your approval.
- **Learning:** when a candidate loses in one market condition (for example on low-volatility days) but does better elsewhere,
  the engine tests one refined version that skips that condition. That reason was found on the screening data, so only
  validation can judge it.
- **Never touched:** MLH-1, MLH-2 and MLH-3, their sealed forward test, the final holdout and your trades.
- **Terms:** *R* is profit or loss measured in units of the amount risked (+1R = won what was risked). *Win rate* is the share of
  trades that made money; a high win rate alone means little if losses are bigger than wins. *Profit factor* is gross profit
  divided by gross loss: above 1 means profitable.
""")


def _candidate_detail(row: dict[str, Any], queue: ResearchQueue, plan) -> None:
    st.markdown(f"#### {row['candidate']} · {theme.badge(row['status'], STATUS_BADGE.get(row['status'], 'neutral'))}",
                unsafe_allow_html=True)
    st.markdown(f"**Question:** {row['question']}")
    st.markdown(f"**What makes it different:** {row['difference']}")
    st.markdown("**Exact rules:**\n" + "\n".join(f"- {line}" for line in T.describe(row["spec"])))
    results = queue.job_results()
    for job in [j for j in queue.jobs(plan.schedule.max_attempts) if j.candidate_id == row["candidate"]]:
        res = (results.get(job.job_id) or {}).get("result")
        if not res:
            st.caption(f"{job.kind}: {job.state} (attempts {job.attempts})"
                       + (f", last message: {job.last_event['message']}" if job.last_event and job.last_event["message"] else ""))
            continue
        stage = res["stage"].capitalize()
        theme.verdict_banner(res["verdict"], res.get("reasons") or [], kind=stage)
        h = res.get("headline") or {}
        theme.kpi_row([
            ("Trades", str(h.get("trades") or 0), "Number of trades in this stage's period"),
            ("Win rate", theme.pct(h.get("win_rate"), 0, ratio=True) if h.get("win_rate") is not None else "—",
             "Share of trades that made money"),
            ("Profit factor", theme.num(h.get("profit_factor")) if h.get("profit_factor") is not None else "—",
             "Gross profit / gross loss, after costs"),
            ("Average per trade", f"{_fmt_r(h.get('expectancy_r'))} R", "Average result per trade in units of risk"),
            ("z-score", theme.num(res.get("z")) if res.get("z") is not None else "—",
             "How far the average result is above zero, compared with how much results vary"),
        ])
        checks = pd.DataFrame(res.get("checks") or [])
        if not checks.empty:
            checks["passed"] = checks["passed"].map({True: "yes", False: "NO"})
            checks["actual"] = checks["actual"].map(lambda v: theme.num(v, 3) if isinstance(v, float) else ("—" if v is None else str(v)))
            checks["required"] = checks["required"].map(str)     # numbers and words mixed: shown as text
            st.dataframe(checks.rename(columns=str.capitalize), hide_index=True, use_container_width=True)
        if res.get("windows"):
            st.caption("Screening windows: " + "; ".join(
                f"{w['window'].replace('..', ' to ')}: {w['trades']} trades, {_fmt_r(w['expectancy_r'])} R" for w in res["windows"]))


def page_research_centre(paths: da.Paths) -> None:
    theme.page_header("Research Centre", "What MarketLab's research engine is doing, what it has found and what it will "
                                         "try next. Every number here is counted from recorded jobs and experiments.",
                      eyebrow="Continuous research")
    try:
        config = load_config(paths.config_dir)
    except Exception as exc:
        c.show_error(exc, paths)
        return
    plan = config.research.automated_research
    if plan is None:
        theme.empty_state("The research engine is off", "config/research.yaml has no automated_research plan.")
        return
    state, message = _feed(paths)
    supported = _supported(paths)
    if not _engine_tables_exist(paths.db_path):
        theme.kpi_row([("Monitoring", "XAUUSD", f"Live feed: {state}. {message}"),
                       ("Strategies with research support", "—" if supported is None else str(supported),
                        "Approved strategies whose latest research verdict is PASS")])
        theme.empty_state("The research engine hasn't run yet",
                          "On the server it runs every 30 minutes by itself. The first cycle creates the research records.")
        _explainer(plan)
        return

    queue = ResearchQueue(paths.db_path)
    budget, attempts = plan.multiple_testing.validation_budget, plan.schedule.max_attempts
    ov = engine.overview(queue, attempts, budget)
    rows = engine.candidate_rows(queue, attempts, budget)
    theme.kpi_row([
        ("Monitoring", "XAUUSD", f"Live feed: {state}. {message}"),
        ("Research jobs running", str(ov["jobs_running"]), "Screening or validation jobs in progress right now"),
        ("Jobs queued", str(ov["jobs_queued"]), "Tests planned and waiting for the next research cycle"),
        ("Experiments today", str(ov["jobs_finished_today"]), "Research jobs finished today (UTC); each records several backtests"),
        ("New hypotheses today", str(ov["new_today"]), "Candidates created today (UTC)"),
    ])
    theme.kpi_row([
        ("Hypotheses tested", f"{ov['screened']} of {ov['candidates']}", "Candidates with at least one finished test"),
        ("Rejected", str(ov["rejected"]), "Failed screening or validation, or too few trades"),
        ("Awaiting validation", str(ov["awaiting_validation"]), "Passed screening; waiting for (or in) stage 2"),
        ("Awaiting forward test", str(ov["awaiting_forward_test"]), "Passed validation; must still pass on new live data"),
        ("Strategies with research support", "—" if supported is None else str(supported),
         "Approved strategies whose latest research verdict is PASS. Only these could be offered for trading."),
    ])
    need = engine.required_z(plan.multiple_testing.family_alpha, budget)
    if ov["awaiting_forward_test"]:
        theme.note(f"{ov['awaiting_forward_test']} candidate(s) passed validation. That is not yet proof: each must still pass "
                   "its own forward test on live data before it can be offered to you.")
    else:
        theme.note(f"No candidate has passed validation yet. Validation budget used: {ov['budget_used']} of {budget} "
                   f"(each needs z of at least {need:.2f}). No strategy is offered for trading without passing every stage "
                   "and your approval.")
    _explainer(plan)

    st.subheader("Latest activity")
    activity = queue.activity(25)
    if activity:
        st.dataframe(pd.DataFrame([{"When (UTC)": a["occurred_at"].replace("T", " ")[:16],
                                    "What": ACTIVITY_TEXT.get(a["kind"], a["kind"]), "Details": a["message"]}
                                   for a in activity]), hide_index=True, use_container_width=True)
    else:
        st.caption("Nothing recorded yet.")

    st.subheader("Up next")
    jobs = sorted([j for j in queue.jobs(attempts) if j.state in ("queued", "running")],
                  key=lambda j: (j.state != "running", -j.priority, j.job_id))
    names = {r["candidate"]: r["rules"] for r in rows}
    if jobs:
        st.dataframe(pd.DataFrame([{"Job": j.job_id, "State": j.state, "Test": {"screen": "Screening", "validate": "Validation"}[j.kind],
                                    "Candidate": j.candidate_id, "Rules": names.get(j.candidate_id, ""), "Why": j.reason}
                                   for j in jobs[:15]]), hide_index=True, use_container_width=True)
    else:
        st.caption("Nothing queued. The next research cycle plans more work if any is left.")

    st.subheader("Candidates")
    if not rows:
        st.caption("No candidates yet.")
        return
    statuses = [s for s in engine.STATUS_ORDER if any(r["status"] == s for r in rows)]
    chosen = st.multiselect("Show", statuses, default=statuses, key="rc_status")
    families = sorted({r["family"] for r in rows})
    fam = st.multiselect("Families", families, default=families, key="rc_family")
    shown = [r for r in rows if r["status"] in chosen and r["family"] in fam]
    table = pd.DataFrame([{"Candidate": r["candidate"], "Status": r["status"], "Rules": r["rules"],
                           "Stage": (r["stage"] or "—").capitalize(), "Trades": r["trades"],
                           "Win rate": None if r["win_rate"] is None else round(100 * r["win_rate"], 1),
                           "Profit factor": None if r["profit_factor"] is None else round(r["profit_factor"], 2),
                           "Avg R": None if r["expectancy_r"] is None else round(r["expectancy_r"], 3),
                           "z": None if r["z"] is None else round(r["z"], 2), "Failed checks": r["failed_checks"],
                           "From": "learning (" + r["parent"] + ")" if r["parent"] else "coverage plan"}
                          for r in shown])
    st.dataframe(table, hide_index=True, use_container_width=True,
                 column_config={"Win rate": st.column_config.NumberColumn(format="%.1f%%")})
    if shown:
        pick = st.selectbox("Look at one candidate", [r["candidate"] for r in shown], key="rc_pick")
        with st.container(border=True):
            _candidate_detail(next(r for r in shown if r["candidate"] == pick), queue, plan)

    tested = [r for r in rows if r["stage"]]
    if tested:
        st.subheader("What the research has found so far, by family")
        frame = pd.DataFrame(tested)
        summary = frame.groupby("family").agg(tested=("candidate", "size"),
                                              best_avg_r=("expectancy_r", "max"),
                                              median_win_rate=("win_rate", "median")).reset_index()
        rejected = frame[frame["status"].str.startswith(("Rejected", "Too few"))].groupby("family").size()
        summary["rejected"] = summary["family"].map(rejected).fillna(0).astype(int)
        summary["median_win_rate"] = (summary["median_win_rate"] * 100).round(1)
        summary["best_avg_r"] = summary["best_avg_r"].round(3)
        st.dataframe(summary.rename(columns={"family": "Family", "tested": "Tested", "rejected": "Rejected",
                                             "best_avg_r": "Best avg R", "median_win_rate": "Median win rate %"}),
                     hide_index=True, use_container_width=True)
        st.caption("Numbers are from each candidate's latest finished stage. A family's best result is the most "
                   "likely to be luck: it was picked as the best of many.")
