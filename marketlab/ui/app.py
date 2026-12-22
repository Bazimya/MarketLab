"""MarketLab dashboard (Streamlit). Presentation only: it shows what the research engine recorded.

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


# --- pages ---------------------------------------------------------------------------------------------------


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
    st.header("Validations and verdicts")
    experiments = da.list_experiments(paths)
    table = da.experiments_table(experiments)
    if table.empty or not table["kind"].isin(["validation summary", "final holdout summary"]).any():
        st.info("No validation has been run yet. Once your settings and data are in place, run:\n\n"
                "`.venv/bin/python -m marketlab validate <dataset id>`")
        return
    summaries = table[table["kind"].isin(["validation summary", "final holdout summary"])]
    st.dataframe(summaries[["created_at", "kind", "strategy", "dataset_id", "status", "verdict", "trades",
                            "profit_factor", "expectancy_r", "max_drawdown_percent"]],
                 hide_index=True, width="stretch")
    choice = st.selectbox("Open a validation", summaries["experiment_id"].tolist(),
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
    "Overview": page_overview,
    "Validations": page_validations,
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
        st.caption("XAUUSD research, read-only view")
        page = st.radio("Go to", list(PAGES), label_visibility="collapsed")
        st.divider()
        if st.button("Sign out"):
            st.session_state.clear()
            st.rerun()
        st.caption(DISCLAIMER)
    PAGES[page](paths)


main()
