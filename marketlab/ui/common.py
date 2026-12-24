"""Shared pieces of the dashboard pages: navigation, error display, cached reads, charts and tables.

Presentation only: every number shown comes from the research engine's records or its tested functions.
"""

from __future__ import annotations

from typing import Any, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.backtest.metrics import DESCRIPTIONS, equity_and_drawdown
from marketlab.research import catalog
from marketlab.research.datasets import ResearchDatasetError, dataset_coverage
from marketlab.ui import data_access as da
from marketlab.ui import theme

DISCLAIMER = ("Historical research only, not trading advice. A PASS means the fixed criteria were met on past data; "
              "it does not guarantee future profit.")


# --- navigation ------------------------------------------------------------------------------------------


def go_to(page: str, **extra: Any) -> None:
    """Button callback: switch page (runs before the sidebar is drawn, so it may set the radio's value)."""
    st.session_state["page"] = page
    st.session_state.update(extra)


def go_button(label: str, page: str, key: str, primary: bool = False, **extra: Any) -> None:
    st.button(label, key=key, on_click=go_to, args=(page,), kwargs=extra, type="primary" if primary else "secondary")


def show_error(exc: Exception, paths: da.Paths) -> None:
    text = da.clean_message(str(exc), paths).replace("\n  - ", "\n- ")
    st.error(text)


# --- cached reads (datasets are write-once, so their id is a safe cache key) ----------------------------------


@st.cache_data(show_spinner=False, max_entries=64)
def coverage(dataset_id: str, data_root: str):
    try:
        return dataset_coverage(dataset_id, data_root)  # type: ignore[arg-type]
    except (ResearchDatasetError, FileNotFoundError, KeyError):
        return None


def dataset_label(row: dict[str, Any] | pd.Series, paths: da.Paths) -> str:
    cov = coverage(row["dataset_id"], str(paths.data_root)) if row.get("has_file", True) else None
    span = (f"{cov.first_bar_utc:%d %b %Y} – {cov.last_bar_utc:%d %b %Y}"
            if cov is not None and cov.first_bar_utc is not None else "record only")
    return f"{row['instrument']} {row['timeframe']} · {span}"


def dataset_labels(paths: da.Paths) -> dict[str, str]:
    table = da.list_datasets(paths)
    return {r["dataset_id"]: dataset_label(r, paths) for _, r in table.iterrows()}


def groups(paths: da.Paths) -> list[catalog.ExperimentGroup]:
    return catalog.group_experiments(da.list_experiments(paths))


def currency(paths: da.Paths) -> str:
    status = da.project_status(paths)
    if status.get("config_error"):
        return ""
    try:
        from marketlab.config import load_config

        return load_config(paths.config_dir).research.account.currency or ""
    except Exception:
        return ""


def trades_for(record: dict[str, Any], paths: da.Paths) -> Optional[pd.DataFrame]:
    return da.load_trades(da.find_reports(paths, record["experiment_id"])["trades"])


# --- charts ---------------------------------------------------------------------------------------------------


def equity_series(trades: pd.DataFrame) -> pd.DataFrame:
    start = float(trades["balance_before"].iloc[0])
    return equity_and_drawdown(trades, start)


def equity_chart(series: pd.DataFrame, ccy: str) -> go.Figure:
    fig = go.Figure(go.Scatter(
        x=series["time"], y=series["balance"], mode="lines", line={"color": theme.SERIES[0], "width": 2},
        hovertemplate="%{x|%d %b %Y %H:%M} UTC<br>Balance %{y:,.2f} " + ccy + "<extra></extra>", name="Balance"))
    fig.add_hline(y=float(series["balance"].iloc[0]), line={"color": theme.BORDER, "width": 1, "dash": "dot"})
    return theme.style_figure(fig, 300, f"Balance ({ccy})" if ccy else "Balance")


def drawdown_chart(series: pd.DataFrame) -> go.Figure:
    fig = go.Figure(go.Scatter(
        x=series["time"], y=-series["drawdown_percent"], mode="lines", fill="tozeroy",
        line={"color": theme.LOSS, "width": 2}, fillcolor="rgba(214,69,69,0.12)", name="Drawdown",
        hovertemplate="%{x|%d %b %Y} UTC<br>Drawdown %{y:.2f}%<extra></extra>"))
    return theme.style_figure(fig, 200, "Below peak (%)")


def polarity_bars(groups_: list[dict[str, Any]], title_unit: str) -> go.Figure:
    labels = [g["group"] for g in groups_]
    values = [g["net_profit"] for g in groups_]
    colours = [theme.SERIES[0] if v >= 0 else theme.LOSS for v in values]
    fig = go.Figure(go.Bar(x=labels, y=values, marker={"color": colours, "cornerradius": 4},
                           customdata=[[g["trades"], g["win_rate"] * 100] for g in groups_],
                           hovertemplate="%{x}<br>Net %{y:,.2f}<br>%{customdata[0]} trades, "
                                         "win rate %{customdata[1]:.0f}%<extra></extra>"))
    return theme.style_figure(fig, 240, title_unit)


def returns_overlay(curves: list[tuple[str, pd.DataFrame]]) -> go.Figure:
    fig = go.Figure()
    for i, (name, series) in enumerate(curves[:3]):
        fig.add_trace(go.Scatter(x=series["time"], y=series["return_percent"], mode="lines", name=name,
                                 line={"color": theme.SERIES[i], "width": 2},
                                 hovertemplate=name + "<br>%{x|%d %b %Y}: %{y:.2f}%<extra></extra>"))
    fig.add_hline(y=0, line={"color": theme.BORDER, "width": 1})
    return theme.style_figure(fig, 320, "Return since start (%)", legend=True)


# --- metric tables ------------------------------------------------------------------------------------------------

METRIC_GROUPS = {
    "Profit": ["net_profit", "return_percent", "gross_profit", "gross_loss", "net_profit_before_costs",
               "ending_balance"],
    "Trade quality": ["trades", "winning_trades", "losing_trades", "win_rate", "profit_factor", "expectancy",
                      "expectancy_r", "average_win", "average_loss", "average_planned_rr", "max_consecutive_wins",
                      "max_consecutive_losses"],
    "Risk and timing": ["max_drawdown", "max_drawdown_percent", "average_holding_hours", "exposure_percent",
                        "ambiguous_trades", "ambiguous_percent", "gap_fills", "time_exits", "end_of_data_exits"],
    "Trading costs": ["total_spread_cost", "total_slippage_cost", "total_commission", "total_swap",
                      "cost_share_of_gross_move"],
}
_MONEY = {"net_profit", "gross_profit", "gross_loss", "net_profit_before_costs", "ending_balance", "expectancy",
          "average_win", "average_loss", "max_drawdown", "total_spread_cost", "total_slippage_cost",
          "total_commission", "total_swap"}
_PERCENT = {"return_percent", "max_drawdown_percent", "exposure_percent", "ambiguous_percent"}
_RATIO_PERCENT = {"win_rate", "cost_share_of_gross_move"}
LABELS = {"expectancy_r": "Expectancy (R)", "average_planned_rr": "Average planned reward:risk",
          "max_drawdown_percent": "Max drawdown (%)", "cost_share_of_gross_move": "Costs as share of price move",
          "net_profit_before_costs": "Net profit before costs", "average_holding_hours": "Average holding (hours)"}


def format_metric(key: str, value: Any, ccy: str) -> str:
    if value is None:
        return "—"
    if key in _MONEY:
        return theme.money(value, ccy)
    if key in _PERCENT:
        return theme.pct(value, 2)
    if key in _RATIO_PERCENT:
        return theme.pct(value, 1, ratio=True)
    return theme.num(value)


def label(key: str) -> str:
    return LABELS.get(key, key.replace("_", " ").capitalize())


def metric_table(metrics: dict[str, Any], keys: list[str], ccy: str) -> pd.DataFrame:
    return pd.DataFrame([{"Metric": label(k), "Value": format_metric(k, metrics.get(k), ccy),
                          "What it means": DESCRIPTIONS.get(k, "")} for k in keys if k in metrics])


def headline_kpis(metrics: dict[str, Any], ccy: str) -> None:
    theme.kpi_row([
        ("Net profit", format_metric("net_profit", metrics.get("net_profit"), ccy), "After every cost"),
        ("Trades", format_metric("trades", metrics.get("trades"), ccy), "Completed simulated trades"),
        ("Win rate", format_metric("win_rate", metrics.get("win_rate"), ccy), "Share of trades above zero"),
        ("Profit factor", format_metric("profit_factor", metrics.get("profit_factor"), ccy),
         "Gross profit ÷ gross loss; above 1 = winners outweigh losers"),
        ("Expectancy", format_metric("expectancy_r", metrics.get("expectancy_r"), ccy) + " R",
         "Average result per trade, in units of the risk taken"),
        ("Max drawdown", format_metric("max_drawdown_percent", metrics.get("max_drawdown_percent"), ccy),
         "Largest fall from a balance peak"),
    ])


def group_table(groups_: list[catalog.ExperimentGroup], labels: dict[str, str]) -> pd.DataFrame:
    rows = []
    for g in groups_:
        m = g.headline_metrics
        rows.append({"Experiment": g.name, "Kind": g.kind, "Strategy": g.strategy,
                     "Dataset": labels.get(g.dataset_id, g.dataset_id), "Period": g.period, "Status": g.status,
                     "Verdict": g.verdict or "—", "Trades": m.get("trades"),
                     "Net profit": m.get("net_profit"), "Profit factor": m.get("profit_factor"),
                     "Expectancy (R)": m.get("expectancy_r"), "Max DD %": m.get("max_drawdown_percent"),
                     "Runs": len(g.members) or 1})
    return pd.DataFrame(rows)


NUMBER_COLUMNS = {
    "Net profit": st.column_config.NumberColumn(format="%.2f"),
    "Profit factor": st.column_config.NumberColumn(format="%.2f"),
    "Expectancy (R)": st.column_config.NumberColumn(format="%.3f"),
    "Max DD %": st.column_config.NumberColumn(format="%.1f"),
    "Win rate %": st.column_config.NumberColumn(format="%.1f"),
}
