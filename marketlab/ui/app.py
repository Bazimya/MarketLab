"""MarketLab dashboard (Streamlit). Presentation only: it shows what the research engine recorded, and its
buttons call the same engine code as the command line (see marketlab/ui/actions.py). No calculations here.

Run locally:   .venv/bin/python -m marketlab ui
Password:      set once with  .venv/bin/python -m marketlab ui-password
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # `streamlit run` puts this file's folder on the path, not the project
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from marketlab.backtest.metrics import DESCRIPTIONS  # noqa: E402
from marketlab.ui import actions  # noqa: E402
from marketlab.ui import auth  # noqa: E402
from marketlab.ui import data_access as da  # noqa: E402

# Settings file (default: the project's .env). The server's own environment always wins over the file.
load_dotenv(os.environ.get("MARKETLAB_ENV_FILE", str(ROOT / ".env")), override=False)

MAX_ATTEMPTS = 5
LOCK_SECONDS = 60
VERDICT_COLOURS = {"PASS": "#1b7f3b", "FAIL": "#b00020", "INCONCLUSIVE": "#8a6d00", "INVALID": "#555555"}
DISCLAIMER = ("Historical research only, not trading advice. A PASS means the fixed criteria were met on past data; "
              "it does not guarantee future profit.")


# --- sign-in --------------------------------------------------------------------------------------------


def login_gate() -> bool:
    state = st.session_state
    if state.get("authenticated"):
        return True
    st.title("MarketLab")
    stored = auth.configured_hash()
    if stored is None:
        st.error("No dashboard password is set, so the dashboard stays locked.\n\n"
                 "On the computer running it, run: `.venv/bin/python -m marketlab ui-password`")
        return False
    if time.time() < state.get("locked_until", 0.0):
        st.error(f"Too many wrong passwords. Try again in {int(state['locked_until'] - time.time()) + 1} seconds.")
        return False
    with st.form("login"):
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if auth.verify_password(password, stored):
            state["authenticated"] = True
            state["failures"] = 0
            st.rerun()
        state["failures"] = state.get("failures", 0) + 1
        if state["failures"] >= MAX_ATTEMPTS:
            state["locked_until"] = time.time() + LOCK_SECONDS
            state["failures"] = 0
            st.error(f"Too many wrong passwords. Try again in {LOCK_SECONDS} seconds.")
        else:
            st.error("Wrong password.")
    return False


# --- small display helpers --------------------------------------------------------------------------------


def verdict_badge(verdict: str | None) -> None:
    if not verdict:
        st.markdown("**No verdict** (single backtests never get one).")
        return
    colour = VERDICT_COLOURS.get(verdict, "#555555")
    st.markdown(f"<div style='background:{colour};color:white;padding:.6rem 1rem;border-radius:6px;"
                f"font-size:1.4rem;font-weight:600'>Verdict: {verdict}</div>", unsafe_allow_html=True)


def show_html_report(path: Path | None) -> None:
    if path is None:
        st.caption("No HTML report file found in the reports folder.")
        return
    with st.expander("Full report", expanded=False):
        components.html(da.read_text_file(path), height=900, scrolling=True)


def run_label(notes: str) -> str:
    """'M5 walk-forward fold 1/4 (validation summary X)' -> 'walk-forward fold 1/4'."""
    return re.sub(r"^M5 |\s*\(validation summary [^)]+\)$", "", notes or "").strip()


def equity_chart(trades: pd.DataFrame) -> go.Figure:
    """Balance after each closed trade, exactly as the engine recorded it."""
    x = [trades["entry_time"].iloc[0]] + trades["exit_time"].tolist()
    y = [trades["balance_before"].iloc[0]] + trades["balance_after"].tolist()
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines+markers", line={"color": "#2563eb", "width": 2},
                               marker={"size": 4}, hovertemplate="%{x|%Y-%m-%d %H:%M} UTC<br>%{y:,.2f}<extra></extra>"))
    fig.update_layout(height=320, margin={"l": 10, "r": 10, "t": 30, "b": 10},
                      title="Balance after each closed trade (closed-trade balance)",
                      yaxis_title="Balance", xaxis_title=None, plot_bgcolor="white")
    fig.update_xaxes(showgrid=True, gridcolor="#eee")
    fig.update_yaxes(showgrid=True, gridcolor="#eee")
    return fig


def metrics_table(metrics: dict) -> pd.DataFrame:
    rows = [{"metric": k, "value": v, "what it means": DESCRIPTIONS.get(k, "")}
            for k, v in metrics.items() if not isinstance(v, (dict, list))]
    return pd.DataFrame(rows).astype({"value": str})


# --- navigation ---------------------------------------------------------------------------------------------


def go_to(page: str, **extra) -> None:
    """Button callback: switch page (runs before the sidebar is drawn, so it is allowed to set its value)."""
    st.session_state["page"] = page
    st.session_state.update(extra)


def go_button(label: str, page: str, key: str, **extra) -> None:
    st.button(label, key=key, on_click=go_to, args=(page,), kwargs=extra)


def step_card(number: int, title: str, done: bool, text: str, button: tuple[str, str] | None, key: str) -> None:
    with st.container(border=True):
        mark = "✅" if done else "⬜"
        st.markdown(f"### {mark} Step {number}: {title}")
        st.markdown(text)
        if button:
            go_button(button[0], button[1], key=key)


def research_datasets(paths: da.Paths, timeframe: str) -> pd.DataFrame:
    table = da.list_datasets(paths)
    return table[(table["kind"] == "base") & (table["timeframe"] == timeframe)]


def show_error(exc: Exception) -> None:
    st.error(str(exc).replace("\n  - ", "\n- "))


# --- guided pages ----------------------------------------------------------------------------------------------


def page_home(paths: da.Paths) -> None:
    st.header("Welcome to MarketLab")
    st.markdown("Follow the four steps from top to bottom. A tick means the step is done.")
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    strategy = status["strategies"][0] if status["strategies"] else None
    timeframe = strategy["timeframe"] if strategy else "M15"
    ready = not status["readiness_problems"]
    datasets = research_datasets(paths, timeframe)
    summaries = [e for e in da.list_experiments(paths) if e.get("verdict")]

    step_card(1, "Fill in your settings", ready,
              "Everything is filled in." if ready else
              f"**{len(status['readiness_problems'])} thing(s)** still need your input (broker details, dates, rules).",
              ("Open settings", "Settings"), "home_settings")
    step_card(2, "Add your MT5 data", not datasets.empty,
              f"{len(datasets)} {timeframe} dataset(s) ready." if not datasets.empty else
              f"Upload a {timeframe} bar export from MetaTrader 5. MarketLab checks it for problems.",
              ("Add data", "Add data"), "home_data")
    step_card(3, "Run a test", bool(summaries),
              f"{len(summaries)} test(s) run so far." if summaries else
              "One click tests the strategy on your data, with trading costs included.",
              ("Run a test", "Run a test"), "home_run")
    step_card(4, "Read the result", bool(summaries),
              f"Latest verdict: **{summaries[0]['verdict']}**." if summaries else "Results appear here after step 3.",
              ("See results", "Results") if summaries else None, "home_results")
    if strategy:
        st.caption(f"Strategy under test: {strategy['name']} v{strategy['version']} ({strategy['timeframe']} bars). "
                   + DISCLAIMER)


def page_settings(paths: da.Paths) -> None:
    st.header("Step 1: Settings")
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    if not status["readiness_problems"]:
        st.success("All the settings needed for a test are filled in.")
    else:
        st.warning("These still need your input before a test can run:")
        for problem in status["readiness_problems"]:
            st.markdown(f"- {problem}")
    st.markdown(f"The settings live in plain text files in the **config** folder (`{paths.config_dir}`):\n"
                "- `instruments.yaml`: your broker's XAUUSD contract details and costs\n"
                "- `sessions.yaml`: your broker's server timezone\n"
                "- `research.yaml`: account size, risk, test dates and pass/fail rules\n\n"
                "Values you don't know yet stay empty (`null`); MarketLab never guesses them.")
    if actions.actions_enabled() and sys.platform == "darwin":
        if st.button("Open the config folder"):
            actions.open_folder(paths.config_dir)
    st.caption("After saving a file, press R on this page (or refresh the browser) to see the change.")

    left, right = st.columns(2)
    with left:
        st.subheader("Current setup")
        st.table(pd.DataFrame([
            {"item": "Instrument check", "value": ", ".join(f"{k}: {v}" for k, v in status["instruments"].items())},
            {"item": "Broker server timezone", "value": status["broker_timezone"] or "NOT SET"},
            *({"item": f"{name.capitalize()} period", "value": value or "NOT SET"}
              for name, value in status["periods"].items()),
            {"item": "Pass/fail rules", "value": status["criteria_status"]},
        ]).set_index("item"))
    with right:
        st.subheader("Pass/fail rules (fixed before testing)")
        st.table(pd.DataFrame([{"rule": k, "value": "not used" if v is None else str(v)}
                               for k, v in status["criteria"].items()]).set_index("rule"))
    with st.expander("Every empty value, by file"):
        for file_name, missing in status["missing"].items():
            st.markdown(f"**{file_name}**: " + (", ".join(f"`{m}`" for m in missing) if missing else "complete"))


def _check_and_prepare(raw_path: Path, timeframe: str, paths: da.Paths) -> None:
    with st.spinner("Checking the data..."):
        report = actions.check_file(raw_path, timeframe, paths)
    st.markdown(f"**{report.row_count:,} bars**, from {report.first_time} to {report.last_time} (broker server time).")
    if not report.issues:
        st.success("No problems found in the data.")
    else:
        st.warning("Some rows were flagged. They are kept and marked, never changed or deleted.")
        st.dataframe(pd.DataFrame([{"problem": i.check, "level": i.severity, "rows": i.count, "meaning": i.message}
                                   for i in report.issues]), hide_index=True, width="stretch")
    status = da.project_status(paths)
    if not status.get("broker_timezone"):
        st.info("The file is saved and checked. To prepare it for testing, MarketLab needs your broker's server "
                "timezone (Step 1: Settings). Then come back and press **Prepare again** below.")
        return
    with st.spinner("Preparing the research dataset (converting to UTC)..."):
        result = actions.prepare_dataset(raw_path, timeframe, paths)
    st.success(f"Ready for testing: dataset **{result.dataset_id}**")
    go_button("Next: run a test", "Run a test", key=f"next_run_{result.dataset_id}")


def page_add_data(paths: da.Paths) -> None:
    st.header("Step 2: Add your MT5 data")
    if not actions.actions_enabled():
        st.info("Adding data is done on your own computer. This online view only shows published results.")
        return
    st.markdown("In MetaTrader 5: **View → Symbols → Bars**, pick XAUUSD and **M15**, choose the dates, "
                "then **Export Bars**. Upload that file here.")
    upload = st.file_uploader("MT5 bar export", type=["csv", "txt"])
    guessed = actions.guess_timeframe(upload.name) if upload else None
    timeframe = st.selectbox("Bar size of this file", actions.TIMEFRAMES,
                             index=actions.TIMEFRAMES.index(guessed or "M15"))
    if upload is not None and st.button("Add and check this file", type="primary"):
        try:
            added = actions.add_uploaded_file(upload.name, upload.getvalue(), paths)
            st.success(("This exact file was already added." if added.already_present else "File saved (read-only).")
                       + f" `{added.raw_path.name}`")
            _check_and_prepare(added.raw_path, timeframe, paths)
        except Exception as exc:  # shown to the user in plain words; nothing is half-written
            show_error(exc)

    files = actions.list_raw_files(paths)
    if files:
        st.divider()
        st.subheader("Files already added")
        chosen = st.selectbox("File", files, format_func=lambda p: p.name)
        tf = st.selectbox("Bar size", actions.TIMEFRAMES,
                          index=actions.TIMEFRAMES.index(actions.guess_timeframe(chosen.name) or "M15"), key="tf_old")
        if st.button("Prepare again"):
            try:
                _check_and_prepare(chosen, tf, paths)
            except Exception as exc:
                show_error(exc)


def page_run(paths: da.Paths) -> None:
    st.header("Step 3: Run a test")
    if not actions.actions_enabled():
        st.info("Tests are run on your own computer. This online view only shows published results.")
        return
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"A settings file has a problem: {status['config_error']}")
        return
    options = status["strategies"]
    strategy = st.selectbox("Strategy", options, index=len(options) - 1,
                            format_func=lambda o: f"{o['name']} v{o['version']} ({o['timeframe']})")
    st.markdown(f"Tests **{strategy['name']} v{strategy['version']}** with trading costs included, on the "
                "development and validation dates. The final holdout is never touched here.")
    if status["readiness_problems"]:
        st.warning("A test can't run until the settings are complete:")
        for problem in status["readiness_problems"]:
            st.markdown(f"- {problem}")
        go_button("Go to settings", "Settings", key="run_to_settings")
        return
    datasets = research_datasets(paths, strategy["timeframe"])
    if datasets.empty:
        st.warning(f"No {strategy['timeframe']} dataset is ready yet.")
        go_button("Add data", "Add data", key="run_to_data")
        return
    dataset_id = st.selectbox("Data to test on", datasets["dataset_id"].tolist())
    sensitivity = st.checkbox("Also try nearby settings, to see if results are stable (slower)", value=True)
    exclude = st.checkbox("Leave out rows flagged as errors (recorded in the report)", value=False)
    if st.button("Run the test", type="primary"):
        try:
            with st.spinner("Running... this can take a few minutes. Keep this page open."):
                job = actions.run_test(dataset_id, paths, strategy_name=strategy["name"],
                                       parameter_sensitivity=sensitivity, exclude_error_rows=exclude)
        except Exception as exc:
            show_error(exc)
            return
        verdict_badge(job.outcome.verdict)
        for reason in job.outcome.reasons:
            st.markdown(f"- {reason}")
        go_button("See the full result", "Results", key="run_to_results",
                  open_result=job.outcome.summary_experiment_id)
        st.caption(DISCLAIMER)


# --- detail pages ---------------------------------------------------------------------------------------------


def page_overview(paths: da.Paths) -> None:
    st.header("Overview")
    status = da.project_status(paths)
    if status.get("config_error"):
        st.error(f"Configuration problem: {status['config_error']}")
        return
    experiments = da.list_experiments(paths)
    summaries = [e for e in experiments if e.get("verdict")]
    ready = not status["readiness_problems"]

    c1, c2, c3, c4 = st.columns(4)
    strategy = status["strategies"][0] if status["strategies"] else None
    c1.metric("Strategy", f"{strategy['name']} v{strategy['version']}" if strategy else "none approved")
    c2.metric("Validation readiness", "READY" if ready else "BLOCKED")
    c3.metric("Latest verdict", summaries[0]["verdict"] if summaries else "none yet")
    c4.metric("Experiments recorded", len(experiments))

    if ready:
        st.success("Every input needed for validation is in place.")
    else:
        st.warning("Validation can't run yet. Missing:")
        for problem in status["readiness_problems"]:
            st.markdown(f"- {problem}")

    left, right = st.columns(2)
    with left:
        st.subheader("Research setup")
        st.table(pd.DataFrame([
            {"item": "Instrument verification", "value": ", ".join(f"{k}: {v}" for k, v in status["instruments"].items())},
            {"item": "Broker server timezone", "value": status["broker_timezone"] or "UNRESOLVED"},
            *({"item": f"{name.capitalize()} period", "value": value or "NOT SET"} for name, value in status["periods"].items()),
            {"item": "Acceptance criteria", "value": status["criteria_status"]},
            {"item": "Config hash", "value": status["config_hash"]},
            {"item": "Code version (git)", "value": (status["git_commit"] or "unavailable")
             + (" (uncommitted changes)" if status["git_dirty"] else "")},
        ]).set_index("item"))
    with right:
        st.subheader("Acceptance criteria (fixed before testing)")
        st.table(pd.DataFrame([{"criterion": k, "value": "not used" if v is None else str(v)}
                               for k, v in status["criteria"].items()]).set_index("criterion"))
    with st.expander("Every missing configuration value"):
        for file_name, missing in status["missing"].items():
            st.markdown(f"**{file_name}**: " + (", ".join(f"`{m}`" for m in missing) if missing else "complete"))
    if strategy:
        st.caption(f"{strategy['name']} v{strategy['version']} ({strategy['timeframe']}): {strategy['approval']}")


def page_validations(paths: da.Paths) -> None:
    st.header("Step 4: Results")
    experiments = da.list_experiments(paths)
    table = da.experiments_table(experiments)
    if table.empty or not table["kind"].isin(["validation summary", "final holdout summary"]).any():
        st.info("No test has been run yet. Results appear here after Step 3.")
        return
    summaries = table[table["kind"].isin(["validation summary", "final holdout summary"])]
    st.dataframe(summaries[["created_at", "kind", "strategy", "dataset_id", "status", "verdict", "trades",
                            "profit_factor", "expectancy_r", "max_drawdown_percent"]],
                 hide_index=True, width="stretch")
    ids = summaries["experiment_id"].tolist()
    wanted = st.session_state.pop("open_result", None)
    choice = st.selectbox("Open a validation", ids, index=ids.index(wanted) if wanted in ids else 0,
                          format_func=lambda i: f"{summaries.set_index('experiment_id').loc[i, 'created_at']}  "
                                                f"{summaries.set_index('experiment_id').loc[i, 'kind']}  ({i})")
    record = next(e for e in experiments if e["experiment_id"] == choice)
    summary = record.get("metrics") or {}
    verdict_badge(record.get("verdict"))
    for reason in summary.get("reasons", []):
        st.markdown(f"- {reason}")
    if summary.get("checks"):
        st.subheader("Criteria checks")
        checks = pd.DataFrame(summary["checks"]).astype({"required": str, "actual": str})
        checks["result"] = checks["passed"].map({True: "pass", False: "FAIL"})
        st.dataframe(checks[["criterion", "required", "actual", "result"]], hide_index=True, width="stretch")
    ci = summary.get("expectancy_r_95ci")
    if ci and ci[0] is not None:
        st.markdown(f"**Uncertainty:** expectancy 95% interval {ci[0]:.3f} to {ci[1]:.3f} R per trade "
                    "(bootstrap; assumes independent trades).")
    if "walk_forward_folds" in summary:
        st.markdown(f"**Walk-forward stability:** {summary['walk_forward_positive_folds']} of "
                    f"{summary['walk_forward_folds']} development windows had positive expectancy.")
    if summary.get("failed_runs"):
        st.error("Failed runs: " + "; ".join(summary["failed_runs"]))

    parts = table[table["part_of"] == choice].copy()
    if not parts.empty:
        st.subheader("Every run in this validation")
        parts["run"] = parts["notes"].map(run_label)
        st.dataframe(parts[["run", "date_range", "status", "trades", "net_profit", "profit_factor", "expectancy_r",
                            "max_drawdown_percent", "experiment_id"]], hide_index=True, width="stretch")
        st.caption("Zero-cost runs are for comparison only and never count toward the verdict.")
    show_html_report(da.find_reports(paths, choice)["html"])
    st.caption(DISCLAIMER)


def page_experiments(paths: da.Paths) -> None:
    st.header("All experiments")
    experiments = da.list_experiments(paths)
    table = da.experiments_table(experiments)
    if table.empty:
        st.info("No experiments recorded yet. Every backtest and validation run will appear here, "
                "including failed ones (nothing is ever deleted).")
        return
    kinds = st.multiselect("Show", sorted(table["kind"].unique()), default=sorted(table["kind"].unique()))
    shown = table[table["kind"].isin(kinds)]
    st.dataframe(shown.drop(columns=["notes"]), hide_index=True, width="stretch")
    if shown.empty:
        return
    choice = st.selectbox("Open an experiment", shown["experiment_id"].tolist())
    record = next(e for e in experiments if e["experiment_id"] == choice)
    verdict_badge(record.get("verdict"))
    info, costs = st.columns(2)
    with info:
        st.subheader("Record")
        st.table(pd.DataFrame([{"field": k, "value": str(record.get(k))} for k in (
            "experiment_id", "status", "strategy_name", "strategy_version", "dataset_id", "dataset_hash",
            "config_hash", "git_commit", "git_dirty", "date_range_start", "date_range_end", "trade_count",
            "validation_status", "created_at", "updated_at")]).set_index("field"))
        if record.get("notes"):
            st.markdown(f"**Notes:** {record['notes']}")
    with costs:
        st.subheader("Cost assumptions")
        st.json(record.get("cost_assumptions") or {}, expanded=False)
    reports = da.find_reports(paths, choice)
    trades = da.load_trades(reports["trades"])
    if trades is not None and not trades.empty:
        st.plotly_chart(equity_chart(trades), width="stretch")
        with st.expander(f"Trades ({len(trades)})"):
            st.dataframe(trades, hide_index=True, width="stretch")
    metrics = record.get("metrics") or {}
    if metrics and "headline" not in metrics:
        st.subheader("Metrics")
        st.dataframe(metrics_table(metrics), hide_index=True, width="stretch")
    show_html_report(reports["html"])


def page_datasets(paths: da.Paths) -> None:
    st.header("Datasets")
    datasets = da.list_datasets(paths)
    if datasets.empty:
        st.info("No processed datasets yet. Export bars from MT5, then:\n\n"
                "`.venv/bin/python -m marketlab data import <file>`\n\n"
                "`.venv/bin/python -m marketlab data process data/raw/XAUUSD/<file> --timeframe M15`")
        return
    st.dataframe(datasets, hide_index=True, width="stretch")
    choice = st.selectbox("Open a dataset", datasets["dataset_id"].tolist())
    manifest = da.dataset_manifest(paths, choice)
    records = manifest.get("records", {})
    if records.get("flag_counts"):
        st.subheader("Problems flagged (rows are kept, never deleted)")
        st.dataframe(pd.DataFrame([{"check": k, "rows": v} for k, v in records["flag_counts"].items()]),
                     hide_index=True)
    report = da.dataset_validation_report(paths, choice)
    if report:
        with st.expander("Data quality report"):
            st.json(report, expanded=False)
    with st.expander("Manifest (provenance record)"):
        st.json(manifest, expanded=False)


def page_strategy(_: da.Paths) -> None:
    st.markdown(da.strategy_rules_markdown())


def page_holdout(paths: da.Paths) -> None:
    st.header("Final holdout log")
    st.markdown("The final holdout is reserved for one last test. Every access is recorded here permanently.")
    events = da.holdout_events(paths)
    if events.empty:
        st.success("The final holdout has never been opened.")
    else:
        st.dataframe(events, hide_index=True, width="stretch")
    st.subheader("Acceptance-criteria changes")
    changes = da.criteria_changes(paths)
    if changes.empty:
        st.markdown("None recorded.")
    else:
        st.dataframe(changes, hide_index=True, width="stretch")


PAGES = {
    "Home": page_home,
    "Settings": page_settings,
    "Add data": page_add_data,
    "Run a test": page_run,
    "Results": page_validations,
    "Overview": page_overview,
    "Experiments": page_experiments,
    "Datasets": page_datasets,
    "Strategy rules": page_strategy,
    "Holdout log": page_holdout,
}


def main() -> None:
    st.set_page_config(page_title="MarketLab", page_icon=":bar_chart:", layout="wide")
    if not login_gate():
        return
    paths = da.Paths.from_environment()
    with st.sidebar:
        st.title("MarketLab")
        st.caption("XAUUSD strategy research")
        page = st.radio("Go to", list(PAGES), key="page", label_visibility="collapsed",
                        captions=["Start here", "Step 1", "Step 2", "Step 3", "Step 4", "More detail", "", "", "", ""])
        st.divider()
        if st.button("Sign out"):
            st.session_state.clear()
            st.rerun()
        st.caption(DISCLAIMER)
    PAGES[page](paths)


main()
