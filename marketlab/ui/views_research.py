"""Strategies, Backtest, Validation, Results and Experiments pages."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Optional

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.research import catalog, explain
from marketlab.research.datasets import suitability
from marketlab.research.jobs import BacktestRequest, check_backtest_request
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.strategies import library
from marketlab.ui import actions
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme


# --- strategies ---------------------------------------------------------------------------------------------------


def page_strategies(paths: da.Paths) -> None:
    theme.page_header("Strategy library", "Every strategy MarketLab knows about, what it does in plain words, and how "
                                          "it has done so far. The frozen rules documents are the authority.")
    groups = c.groups(paths)
    try:
        from marketlab.live import scanner
        standings = scanner.standings(paths)
    except Exception:
        standings = {}
    for card in library.cards():
        with st.container(border=True):
            head, side = st.columns([3, 1])
            head.markdown(f"### {theme.esc(card.name)}")
            head.markdown(f"{theme.badge('v' + card.version if card.version else 'no version', 'neutral')} "
                          f"{theme.badge(card.status, 'ok' if card.runnable else 'blocked')} "
                          f"{theme.badge(card.implementation.split(' (')[0], 'ok' if card.runnable else 'blocked')}",
                          unsafe_allow_html=True)
            head.markdown(card.summary)
            side.markdown(f"<div class='ml-note'>Instrument: {theme.esc(', '.join(card.instruments) or '—')}<br>"
                          f"Bars: {theme.esc(card.timeframe or '—')}</div>", unsafe_allow_html=True)
            if card.runnable and actions.actions_enabled():
                side.button("Backtest this", key=f"bt_{card.key}", on_click=c.go_to, args=("Backtest",),
                            kwargs={"backtest_strategy": card.key})
            st.caption(card.provenance)
            if card.runnable:
                a, b, d = st.columns(3)
                with a:
                    st.markdown("**When it trades**")
                    st.markdown("\n".join(f"- {x}" for x in card.conditions))
                with b:
                    st.markdown("**Entry**")
                    st.markdown("\n".join(f"- {x}" for x in card.entry))
                with d:
                    st.markdown("**Exit and risk**")
                    st.markdown("\n".join(f"- {x}" for x in card.exit + card.risk))
                _standing(card, standings.get(card.key))
                _history(card, [g for g in groups if g.strategy.split(" v")[0] == card.key])
                versions = [v for v in da.list_strategy_versions(paths) if v.record["base_name"] == card.key]
                if versions:
                    st.markdown(f"**Experimental versions:** {len(versions)} (" + ", ".join(
                        f"{theme.esc(v.record['version'])} {theme.esc(v.status_text.lower())}" for v in versions) + ")",
                        unsafe_allow_html=True)
                if versions or actions.actions_enabled():
                    c.go_button("Experimental versions" if versions else "Propose an improvement",
                                "Strategy versions", key=f"ver_{card.key}",
                                **({"ver_filter": card.key} if versions else {}))
                with st.expander("Parameters, sensitivity values and full rules"):
                    st.dataframe(pd.DataFrame([{"Parameter": k, "Approved value": str(v),
                                                "Checked nearby (development only)":
                                                    ", ".join(map(str, card.sensitivity.get(k, []))) or "—"}
                                               for k, v in card.params.items()]), hide_index=True, width="stretch")
                    st.markdown(da.strategy_rules_markdown(card.rules_doc))
            else:
                with st.expander("Why it isn't available"):
                    st.markdown(da.strategy_rules_markdown(card.rules_doc))
    theme.note("Strategy rules can't be edited here: a changed rule is a new version with its own approval and tests "
               "(see Strategy versions).")


def _standing(card, s) -> None:
    """Where the strategy stands now: its verdicts and what that means for live use."""
    if s is None:
        return
    verdict = s.verdict or "untested"
    rows = [("Research verdict", f"{theme.badge(verdict, s.verdict or 'neutral')} from the {theme.esc(s.source)}"),
            ("Out-of-sample check", theme.badge(s.out_of_sample, s.out_of_sample) + f" {theme.esc(s.out_of_sample_check)}"
             if s.out_of_sample else "not run"),
            ("Live", theme.esc("signals watched and shown on Trade opportunities; "
                               + ("the research supports it" if s.supported else
                                  "not supported by the research, so its signals are not recommendations")))]
    theme.rows(rows)
    st.caption(explain.explain_verdict(s.verdict))


def _history(card, mine: list) -> None:
    """Every recorded experiment of this strategy, newest first, any version."""
    if not mine:
        theme.note("No research recorded yet.")
        return
    with st.expander(f"Research history ({len(mine)} experiment(s))"):
        st.dataframe(pd.DataFrame([{
            "Date": g.created_at[:10], "Version": g.strategy.split(" v")[-1], "Experiment": g.kind,
            "Period": g.period, "Verdict": g.verdict or "—", "Trades": g.headline_metrics.get("trades"),
            "Profit factor": g.headline_metrics.get("profit_factor"),
            "Expectancy (R)": g.headline_metrics.get("expectancy_r"),
        } for g in mine]), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
        judged = [g for g in mine if g.verdict]
        if judged:
            c.go_button("Open the latest verdict in Results", "Results", f"lib_open_{card.key}",
                        open_result=judged[0].group_id)


# --- shared: dataset choice ---------------------------------------------------------------------------------------------


def _datasets_for(paths: da.Paths, timeframe: str) -> pd.DataFrame:
    table = da.list_datasets(paths)
    return table[(table["kind"] == "base") & (table["timeframe"] == timeframe) & table["has_file"]]


# --- backtest -------------------------------------------------------------------------------------------------------------


def page_backtest(paths: da.Paths) -> None:
    theme.page_header("New backtest", "Test an approved strategy on a period you choose, with your capital, risk and "
                                      "costs. Recorded as an experiment. A single backtest gets no pass/fail verdict.")
    if not actions.actions_enabled():
        st.info("Running tests is switched off on this copy of MarketLab (MARKETLAB_UI_ACTIONS=off).")
        return
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    config = load_config(paths.config_dir)
    spec = config.instruments.instruments.get("XAUUSD")
    ccy = config.research.account.currency or ""

    st.subheader("1 · Strategy")
    names = list(APPROVED_STRATEGIES)
    wanted = st.session_state.pop("backtest_strategy", None)
    if wanted in names:
        st.session_state["bt_strategy"] = wanted
    name = st.selectbox("Strategy", names, index=len(names) - 1, key="bt_strategy",
                        format_func=lambda n: library.card(n).name if library.card(n) else n)
    module = APPROVED_STRATEGIES[name]
    st.caption(library.card(name).summary + f" Runs exactly as approved (v{module.VERSION}); rules can't be changed here.")

    st.subheader("2 · Dataset")
    datasets = _datasets_for(paths, module.TIMEFRAME)
    if datasets.empty:
        theme.empty_state(f"No {module.TIMEFRAME} dataset yet", "Import a bar export first.")
        c.go_button("Import data", "Import data", "bt_import", primary=True)
        return
    labels = {r["dataset_id"]: c.dataset_label(r, paths) for _, r in datasets.iterrows()}
    dataset_id = st.selectbox("Dataset", list(labels), format_func=lambda i: labels[i], key="bt_dataset")
    cov = c.coverage(dataset_id, str(paths.data_root))
    manifest = da.dataset_manifest(paths, dataset_id)
    checks = suitability(manifest, cov, module.TIMEFRAME, config.research.periods)
    blocked = [x for x in checks if x.status == "blocked"]
    for x in blocked:
        st.error(f"{x.check}: {x.detail}")
    first, last = cov.first_bar_utc.date(), cov.last_bar_utc.date()

    st.subheader("3 · Testing period")
    periods = config.research.periods
    presets = {"Validation period": periods.validation, "Development period": periods.development}
    choice = st.radio("Period", list(presets) + ["Custom dates"], horizontal=True, key="bt_preset")
    if choice != "Custom dates" and presets[choice].is_set():
        start, end = max(presets[choice].start, first), min(presets[choice].end, last)
        st.caption(f"{start} to {end} (UTC days)")
    else:
        a, b = st.columns(2)
        start = a.date_input("From (UTC)", value=max(first, last - timedelta(days=365)), min_value=first,
                             max_value=last, key="bt_from")
        end = b.date_input("To (UTC)", value=min(last, periods.holdout.start - timedelta(days=1))
                           if periods.holdout.is_set() and periods.holdout.start > first else last,
                           min_value=first, max_value=last, key="bt_to")
    if periods.holdout.is_set():
        st.caption(f"The final holdout ({periods.holdout.start} to {periods.holdout.end}) can't be used here.")

    st.subheader("4 · Capital and risk")
    a, b = st.columns(2)
    capital = a.number_input(f"Starting capital ({ccy})", min_value=0.0,
                             value=float(config.research.account.starting_balance or 10000), step=1000.0, key="bt_capital")
    risk = b.number_input("Risk per trade (% of balance)", min_value=0.0, max_value=10.0,
                          value=float(config.research.account.risk_per_trade_percent or 1.0), step=0.25, key="bt_risk",
                          help="The position size is set so that hitting the stop loses this share of the balance. "
                               "If even the smallest lot would risk more, the trade is skipped.")

    st.subheader("5 · Trading costs")
    st.caption("Costs are always included. You can make them harsher than your settings to stress the result, "
               "never lighter.")
    a, b = st.columns(2)
    multiplier = a.select_slider("Spread", options=[1.0, 1.25, 1.5, 2.0, 3.0], value=1.0, key="bt_spread",
                                 format_func=lambda m: "as configured" if m == 1.0 else f"× {m:g}")
    base_slip = float(spec.slippage.points or 0.0) if spec else 0.0
    slippage = b.number_input("Slippage per fill (points)", min_value=base_slip, value=base_slip, step=1.0,
                              key="bt_slippage")
    if spec:
        theme.rows([("Spread (configured)", f"{spec.spread.fixed_points:g} points · {spec.spread.source_category}"),
                    ("Commission", f"{spec.commission.type} · {spec.commission.source_category}"),
                    ("Swap", "swap-free account" if spec.swap.is_swap_free() else f"{spec.swap.long} / {spec.swap.short}")])

    st.subheader("6 · Name and options")
    run_name = st.text_input("Name (optional)", max_chars=80, placeholder="e.g. MLH-3 with double spread", key="bt_name")
    exclude = False
    if cov.error_rows:
        exclude = st.checkbox(f"Leave out the {cov.error_rows} rows flagged as errors (recorded with the result)",
                              key="bt_exclude")

    st.subheader("7 · Review")
    request = BacktestRequest(strategy_name=name, dataset_id=dataset_id, start=start, end=end, starting_balance=capital,
                              risk_percent=risk, spread_multiplier=multiplier,
                              slippage_points=None if slippage == base_slip else slippage, name=run_name,
                              exclude_error_rows=exclude)
    problems = check_backtest_request(request, config) + [f"{x.check}: {x.detail}" for x in blocked]
    if cov.error_rows and not exclude:
        problems.append("the dataset has error rows: tick the option to leave them out")
    theme.rows([("Strategy", theme.esc(f"{name} v{module.VERSION}")), ("Dataset", theme.esc(labels[dataset_id])),
                ("Period", f"{start} to {end}"), ("Starting capital", theme.money(capital, ccy)),
                ("Risk per trade", f"{risk:g}%"),
                ("Spread", "as configured" if multiplier == 1.0 else f"× {multiplier:g} (stress test)"),
                ("Slippage", f"{slippage:g} points" + ("" if slippage == base_slip else " (stress test)"))])
    if problems:
        st.warning("Fix these before running:\n\n" + "\n".join(f"- {p}" for p in problems))

    st.subheader("8 · Run")
    if st.button("Run the backtest", type="primary", disabled=bool(problems), key="bt_run"):
        try:
            with st.spinner("Running… this takes a few seconds to a minute."):
                job = actions.run_backtest(request, paths)
        except Exception as exc:
            c.show_error(exc, paths)
            return
        st.success("Done. The backtest is recorded in Experiments.")
        c.headline_kpis(job.outcome.metrics, ccy)
        c.go_button("See the full results", "Results", "bt_results", primary=True,
                    open_result=job.outcome.experiment_id)
    theme.note(c.DISCLAIMER)


# --- validation -------------------------------------------------------------------------------------------------------------


def page_validation(paths: da.Paths) -> None:
    theme.page_header("Full validation", "The complete test that gives a verdict: walk-forward on the development "
                                         "period, the validation period at 1×, 1.5× and 2× spread, and nearby "
                                         "parameter values. Uses your fixed settings. The final holdout is never "
                                         "touched here.")
    if not actions.actions_enabled():
        st.info("Running tests is switched off on this copy of MarketLab (MARKETLAB_UI_ACTIONS=off).")
        return
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    options = status["strategies"]
    strategy = st.selectbox("Strategy", options, index=len(options) - 1,
                            format_func=lambda o: f"{o['name']} v{o['version']} ({o['timeframe']})")
    if status["readiness_problems"]:
        st.warning("A validation can't run until the settings are complete:\n\n"
                   + "\n".join(f"- {p}" for p in status["readiness_problems"]))
        c.go_button("Go to settings", "Settings", key="val_to_settings")
        return
    datasets = _datasets_for(paths, strategy["timeframe"])
    if datasets.empty:
        theme.empty_state(f"No {strategy['timeframe']} dataset yet", "Import a bar export first.")
        c.go_button("Import data", "Import data", key="val_to_data")
        return
    labels = {r["dataset_id"]: c.dataset_label(r, paths) for _, r in datasets.iterrows()}
    dataset_id = st.selectbox("Dataset", list(labels), format_func=lambda i: labels[i])
    theme.rows([("Development", status["periods"]["development"]), ("Validation", status["periods"]["validation"]),
                ("Pass/fail rules", status["criteria_status"])])
    sensitivity = st.checkbox("Also try nearby parameter values, to see if results are stable (slower)", value=True)
    exclude = st.checkbox("Leave out rows flagged as errors (recorded in the report)", value=False)
    if st.button("Run the validation", type="primary"):
        try:
            with st.spinner("Running… this can take a few minutes. Keep this page open."):
                job = actions.run_test(dataset_id, paths, strategy_name=strategy["name"],
                                       parameter_sensitivity=sensitivity, exclude_error_rows=exclude)
        except Exception as exc:
            c.show_error(exc, paths)
            return
        theme.verdict_banner(job.outcome.verdict, job.outcome.reasons)
        c.go_button("See the full result", "Results", key="val_to_results",
                    open_result=job.outcome.summary_experiment_id)
    theme.note(c.DISCLAIMER)


# --- results ---------------------------------------------------------------------------------------------------------------------


def page_results(paths: da.Paths) -> None:
    theme.page_header("Results", "Equity, drawdown, trades and every metric of a recorded experiment, after costs.")
    groups = c.groups(paths)
    if not groups:
        theme.empty_state("No results yet", "Run a backtest or a full validation; its results appear here.")
        return
    wanted = st.session_state.pop("open_result", None)
    target = catalog.find_group(groups, wanted) if wanted else None
    ids = [g.group_id for g in groups]
    if target is not None:
        st.session_state["results_group"] = target.group_id
    elif st.session_state.get("results_group") not in ids:
        st.session_state.pop("results_group", None)
    by_id = {g.group_id: g for g in groups}
    group = by_id[st.selectbox("Experiment", ids, key="results_group", format_func=lambda i: by_id[i].name)]
    ccy = c.currency(paths)

    record: Optional[dict[str, Any]] = group.headline or (group.summary if group.kind == catalog.KIND_BACKTEST else None)
    if group.members:
        run_ids = [m["experiment_id"] for m in group.members]
        default = run_ids.index(group.headline["experiment_id"]) if group.headline else 0
        if wanted in run_ids:
            default = run_ids.index(wanted)
        members = {m["experiment_id"]: m for m in group.members}
        run_id = st.selectbox("Run", run_ids, index=default, key=f"results_run_{group.group_id}",
                              format_func=lambda i: catalog.role(members[i])
                              + ("  (headline)" if group.headline and i == group.headline["experiment_id"] else ""))
        record = members[run_id]

    summary = group.summary.get("metrics") or {}
    if group.kind != catalog.KIND_BACKTEST:
        theme.verdict_banner(group.verdict, summary.get("reasons", []), kind=f"{group.kind} verdict")
    else:
        theme.verdict_banner(None)

    if record is None:
        st.warning("This experiment has no headline run with trades.")
        return
    if catalog.is_comparison_only(record):
        st.warning("Zero-cost comparison run: shown only to make costs visible. Never a headline result.")
    metrics = record.get("metrics") or {}
    settings = (metrics.get("data_info") or {}).get("backtest_settings") or {}
    theme.note(f"Showing: {catalog.role(record)} · {catalog.evaluated_window(record) or catalog.data_span(record)}"
               + ("" if catalog.evaluated_window(record) else " (dates include warm-up bars)"))
    c.headline_kpis(metrics, ccy)
    _meaning(paths, group, record, metrics, ccy)

    tabs = st.tabs(["Equity and drawdown", "Trades", "All metrics", "Breakdowns"]
                   + (["Validation detail"] if group.kind != catalog.KIND_BACKTEST else []) + ["Record"])
    trades = c.trades_for(record, paths)
    with tabs[0]:
        if trades is None or trades.empty:
            theme.empty_state("No trades", "This run produced no trades, so there is no equity curve.")
        else:
            series = c.equity_series(trades)
            st.markdown("**Balance after each closed trade**")
            st.plotly_chart(c.equity_chart(series, ccy), width="stretch")
            st.markdown("**Drawdown**: how far the balance was below its previous peak")
            st.plotly_chart(c.drawdown_chart(series), width="stretch")
            theme.note("Measured on the closed-trade balance; losses inside an open trade can make the real "
                       "drawdown deeper.")
    with tabs[1]:
        if trades is None or trades.empty:
            st.markdown("No trades.")
        else:
            _trade_history(trades, record["experiment_id"])
    with tabs[2]:
        for title, keys in c.METRIC_GROUPS.items():
            st.markdown(f"**{title}**")
            st.dataframe(c.metric_table(metrics, keys, ccy), hide_index=True, width="stretch")
        if metrics.get("rejected_proposals"):
            st.info(f"{metrics['rejected_proposals']} trade signals were skipped by the risk rules (for example, the "
                    "smallest lot would have risked more than the chosen risk per trade).")
    with tabs[3]:
        _breakdowns(metrics, ccy)
    if group.kind != catalog.KIND_BACKTEST:
        with tabs[4]:
            _validation_detail(group, summary)
    with tabs[-1]:
        _record(record, group, settings, paths)
    theme.note(c.DISCLAIMER)


TONE_BADGE = {"good": ("Good", "ok"), "bad": ("Weak", "blocked"), "caution": ("Caution", "warning"),
              "neutral": ("Note", "neutral")}


def _meaning(paths: da.Paths, group: catalog.ExperimentGroup, record: dict[str, Any], metrics: dict[str, Any],
             ccy: str) -> None:
    """The plain-English reading of this run (marketlab/research/explain.py)."""
    try:
        criteria = load_config(paths.config_dir).research.acceptance_criteria
    except Exception:
        criteria = None
    headline = group.headline is not None and record.get("experiment_id") == group.headline.get("experiment_id")
    ci = group.summary.get("expectancy_r_95ci") if headline else None
    with st.container(border=True):
        st.markdown("**What this result means**")
        st.markdown(theme.esc(explain.explain_verdict(group.verdict if group.kind != catalog.KIND_BACKTEST else None)))
        for line in explain.explain_run(metrics, criteria, ci, ccy):
            label, style = TONE_BADGE[line.tone]
            st.markdown(f"{theme.badge(label, style)} {theme.esc(line.text)}", unsafe_allow_html=True)
        if group.kind == catalog.KIND_AUTOMATED:
            st.caption("The research engine judges its candidates by a stricter bar than these fixed rules: it raises "
                       "the bar for every extra idea it tests (see the Research Centre). A candidate can meet several "
                       "fixed rules below and still fail that bar.")
        elif not headline and group.kind != catalog.KIND_BACKTEST:
            st.caption("This is not the run the verdict was judged on; the fixed rules are shown for comparison only.")


def _trade_history(trades: pd.DataFrame, key: str) -> None:
    a, b = st.columns(2)
    side = a.multiselect("Direction", sorted(trades["direction"].unique()), key=f"dir_{key}")
    reason = b.multiselect("Exit reason", sorted(trades["exit_reason"].unique()), key=f"exit_{key}")
    shown = trades
    if side:
        shown = shown[shown["direction"].isin(side)]
    if reason:
        shown = shown[shown["exit_reason"].isin(reason)]
    table = pd.DataFrame({
        "Entry (UTC)": shown["entry_time"].dt.strftime("%Y-%m-%d %H:%M"), "Direction": shown["direction"],
        "Lots": shown["lots"], "Entry": shown["entry_fill"], "Stop": shown["stop_price"],
        "Target": shown["take_profit_price"], "Exit (UTC)": shown["exit_time"].dt.strftime("%Y-%m-%d %H:%M"),
        "Exit": shown["exit_fill"], "Exit reason": shown["exit_reason"].str.replace("_", " "),
        "Net result": shown["net_pnl"], "R": shown["r_multiple"],
        "Costs": shown["spread_cost"] + shown["slippage_cost"] + shown["commission"] - shown["swap"],
        "Ambiguous": shown["ambiguous"], "Balance after": shown["balance_after"], "Why": shown["explanation"],
    })
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "Net result": st.column_config.NumberColumn(format="%.2f"), "R": st.column_config.NumberColumn(format="%.2f"),
        "Costs": st.column_config.NumberColumn(format="%.2f"),
        "Balance after": st.column_config.NumberColumn(format="%.2f"),
        "Target": st.column_config.NumberColumn(format="%.2f"), "Stop": st.column_config.NumberColumn(format="%.2f")})
    st.caption(f"{len(shown)} of {len(trades)} trades. 'Ambiguous' = stop and target both touched in one bar; counted "
               "as a stop (conservative). Costs = spread + slippage + commission − swap.")
    st.download_button("Download trades (CSV)", trades.to_csv(index=False).encode("utf-8"),
                       file_name=f"trades_{key[:8]}.csv", mime="text/csv", key=f"dl_{key}")


def _breakdowns(metrics: dict[str, Any], ccy: str) -> None:
    def table(rows: Any) -> pd.DataFrame:
        return pd.DataFrame([{"Group": r["group"], "Trades": r["trades"], "Net profit": r["net_profit"],
                              "Win rate %": r["win_rate"] * 100} for r in rows])

    direction = metrics.get("by_direction")
    if isinstance(direction, list) and direction:
        st.markdown("**Long versus short**")
        st.dataframe(table(direction), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
    years = metrics.get("by_year")
    if isinstance(years, list) and years:
        st.markdown("**By year** (net profit after costs)")
        st.plotly_chart(c.polarity_bars(years, f"Net ({ccy})"), width="stretch")
    months = metrics.get("by_month")
    if isinstance(months, list) and months:
        st.markdown("**By month**")
        st.plotly_chart(c.polarity_bars(months, f"Net ({ccy})"), width="stretch")
        with st.expander("Monthly table"):
            st.dataframe(table(months), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
    sessions = metrics.get("by_session")
    if isinstance(sessions, list) and sessions:
        st.markdown("**By trading session at entry**")
        st.dataframe(table(sessions), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)


def _run_rows(members: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for m in members:
        x = m.get("metrics") or {}
        rows.append({"Run": catalog.role(m), "Period": catalog.evaluated_window(m) or catalog.data_span(m),
                     "Status": m["status"], "Trades": x.get("trades"), "Net profit": x.get("net_profit"),
                     "Profit factor": x.get("profit_factor"), "Expectancy (R)": x.get("expectancy_r"),
                     "Max DD %": x.get("max_drawdown_percent")})
    return pd.DataFrame(rows)


def _validation_detail(group: catalog.ExperimentGroup, summary: dict[str, Any]) -> None:
    checks = summary.get("checks") or []
    if checks:
        st.markdown("**Fixed criteria**")
        st.dataframe(pd.DataFrame([{"Criterion": x["criterion"].replace("_", " "), "Required": str(x["required"]),
                                    "Actual": str(x["actual"]), "Result": "pass" if x["passed"] else "FAIL"}
                                   for x in checks]), hide_index=True, width="stretch")
    ci = summary.get("expectancy_r_95ci")
    if ci and ci[0] is not None:
        st.markdown(f"**Uncertainty:** the 95% range for expectancy is {ci[0]:.3f} to {ci[1]:.3f} R per trade "
                    "(bootstrap; assumes trades are independent).")
    if summary.get("cost_sensitivity"):
        st.markdown("**Costs:** the same evaluated days at each cost level in the plan")
        st.dataframe(pd.DataFrame([{"Spread": f"x{r['spread_multiplier']}", "Trades": r["trades"],
                                    "Net profit": r["net_profit"], "Profit factor": r["profit_factor"],
                                    "Expectancy (R)": r["expectancy_r"], "Max drawdown %": r["max_drawdown_percent"]}
                                   for r in summary["cost_sensitivity"]]), hide_index=True, width="stretch")
    if "walk_forward_folds" in summary:
        st.markdown(f"**Stability:** {summary['walk_forward_positive_folds']} of {summary['walk_forward_folds']} "
                    "development windows had positive expectancy.")
    if summary.get("failed_runs"):
        st.error("Failed runs: " + "; ".join(summary["failed_runs"]))
    st.markdown("**Every run in this experiment**")
    st.dataframe(_run_rows(group.members), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
    st.caption("Each run is a separate recorded backtest. Zero-cost runs are comparison only and never count toward "
               "the verdict. Sensitivity runs move one parameter at a time on the development period.")


def _record(record: dict[str, Any], group: catalog.ExperimentGroup, settings: dict[str, Any], paths: da.Paths) -> None:
    theme.rows([("Experiment", theme.esc(group.name)), ("This run", theme.esc(catalog.role(record))),
                ("Run id", theme.esc(record["experiment_id"])), ("Experiment id", theme.esc(group.group_id)),
                ("Dataset id", theme.esc(record["dataset_id"])), ("Dataset SHA-256", theme.esc(record["dataset_hash"])),
                ("Settings fingerprint", theme.esc(record["config_hash"][:16])),
                ("Code version", theme.esc(f"{record.get('git_commit') or 'unknown'}"
                                           + (" (uncommitted changes)" if record.get("git_dirty") else ""))),
                ("Recorded", theme.esc(record["created_at"])), ("Status", theme.esc(record["status"]))])
    if settings:
        st.markdown("**Backtest settings**")
        st.json(settings, expanded=False)
    st.markdown("**Cost assumptions**")
    st.json(record.get("cost_assumptions") or {}, expanded=False)
    reports = da.find_reports(paths, record["experiment_id"])
    if reports["html"] is not None:
        with st.expander("Full text report"):
            st.text(da.read_text_file(reports["text"]) if reports["text"] else "")


# --- experiments ------------------------------------------------------------------------------------------------------------------


MANUAL = "All except automated research"


def page_experiments(paths: da.Paths) -> None:
    theme.page_header("Experiments", "Every research experiment ever run, failed ones included. Nothing is deleted.")
    groups = c.groups(paths)
    if not groups:
        theme.empty_state("No experiments yet", "Every backtest and validation will appear here.")
        return
    labels = c.dataset_labels(paths)
    f1, f2, f3, f4 = st.columns([2, 1, 1, 1])
    query = f1.text_input("Search", placeholder="name, strategy or dataset", key="exp_query")
    strategy = f2.selectbox("Strategy", ["All"] + sorted({g.strategy for g in groups}), key="exp_strategy")
    kind = f3.selectbox("Kind", [MANUAL, "All", catalog.KIND_VALIDATION, catalog.KIND_HOLDOUT, catalog.KIND_OUT_OF_SAMPLE,
                                  catalog.KIND_BACKTEST, catalog.KIND_AUTOMATED],
                        key="exp_kind",
                        help="Automated research runs (hundreds of candidates) are hidden unless chosen here; the "
                             "Research Centre page summarises them.")
    verdict = f4.selectbox("Verdict", ["All", "PASS", "FAIL", "INCONCLUSIVE", "INVALID", "No verdict"], key="exp_verdict")
    shown = [g for g in groups
             if (strategy == "All" or g.strategy == strategy)
             and (kind == "All" or g.kind == kind or (kind == MANUAL and g.kind != catalog.KIND_AUTOMATED))
             and (verdict == "All" or (g.verdict or "No verdict") == verdict)
             and (not query or query.lower() in f"{g.name} {g.dataset_id} {labels.get(g.dataset_id, '')}".lower())]
    if not shown:
        theme.empty_state("No experiment matches", "Clear the search or filters.")
        return
    st.dataframe(c.group_table(shown, labels), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
    theme.note("One validation is one experiment made of many recorded runs (folds, cost scenarios, sensitivity). "
               "The Runs column counts them; open an experiment to see each.")

    tab_open, tab_compare = st.tabs(["Open an experiment", "Compare experiments"])
    by_id = {g.group_id: g for g in shown}
    with tab_open:
        gid = st.selectbox("Experiment", list(by_id), format_func=lambda i: by_id[i].name, key="exp_open")
        group = by_id[gid]
        m = group.headline_metrics
        if group.verdict:
            st.markdown(theme.badge(group.verdict, group.verdict), unsafe_allow_html=True)
        theme.rows([("Kind", group.kind), ("Strategy", theme.esc(group.strategy)),
                    ("Dataset", theme.esc(labels.get(group.dataset_id, group.dataset_id))),
                    ("Period", theme.esc(group.period)), ("Status", theme.esc(group.status)),
                    ("Headline", f"{m.get('trades') or 0} trades · PF {theme.num(m.get('profit_factor'))} · "
                                 f"{theme.num(m.get('expectancy_r'), 3)} R · net {theme.money(m.get('net_profit'), '')}")])
        if group.members:
            st.dataframe(_run_rows(group.members), hide_index=True, width="stretch", column_config=c.NUMBER_COLUMNS)
        c.go_button("Open in Results", "Results", f"exp_to_results_{gid}", primary=True, open_result=gid)
        with st.expander("Technical record (ids for traceability)"):
            rows = [group.summary] + group.members
            st.dataframe(pd.DataFrame([{"Run": catalog.role(r), "Id": r["experiment_id"], "Created": r["created_at"],
                                        "Status": r["status"], "Code version": r.get("git_commit"),
                                        "Settings fingerprint": r["config_hash"][:16], "Dataset SHA-256": r["dataset_hash"]}
                                       for r in rows]), hide_index=True, width="stretch")
            st.json(json.loads(json.dumps(group.summary.get("cost_assumptions") or {})), expanded=False)
    with tab_compare:
        chosen = st.multiselect("Choose two or three experiments", list(by_id), max_selections=3,
                                format_func=lambda i: by_id[i].name, key="exp_compare")
        picked = [by_id[i] for i in chosen]
        problems = catalog.comparison_problems(picked)
        if len(picked) < 2:
            st.caption("Pick at least two. Their headline numbers and return curves appear side by side.")
            return
        for p in problems:
            st.warning(f"Compare with care: {p}.")
        st.dataframe(pd.DataFrame(catalog.comparison_rows(picked)), hide_index=True, width="stretch",
                     column_config={"win_rate": st.column_config.NumberColumn(format="%.3f"),
                                    "profit_factor": st.column_config.NumberColumn(format="%.2f"),
                                    "expectancy_r": st.column_config.NumberColumn(format="%.3f"),
                                    "net_profit": st.column_config.NumberColumn(format="%.2f"),
                                    "max_drawdown_percent": st.column_config.NumberColumn(format="%.1f")})
        curves = []
        for g in picked:
            if g.headline is None:
                continue
            trades = c.trades_for(g.headline, paths)
            if trades is not None and not trades.empty:
                curves.append((f"{g.strategy} · {g.kind} {g.created_at[:10]}", c.equity_series(trades)))
        if curves:
            st.plotly_chart(c.returns_overlay(curves), width="stretch")
            theme.note("Return in percent of each run's own starting balance, so different capital sizes compare fairly. "
                       "Periods may differ: compare shapes, not dates.")
