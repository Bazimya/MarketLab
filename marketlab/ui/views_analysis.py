"""Market analysis page: today's gold market in the research's own terms, and what the research says about
conditions like these. Presentation only; the analysis is in marketlab/live/analysis.py. Not a signal."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.live import analysis as an
from marketlab.live.feed import feed_status
from marketlab.research import insights
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme
from marketlab.ui.views_insights import _labelled
from marketlab.ui.views_live import _banner, _research_bars, _store

HISTORY_DAYS = 420          # enough completed days for ATR(14) plus the 250-day volatility comparison


def _latest_dataset(paths: da.Paths) -> pd.Series | None:
    table = da.list_datasets(paths)
    base = table[(table["kind"] == "base") & (table["timeframe"] == "M15") & table["has_file"]]
    return None if base.empty else base.sort_values("processed_at").iloc[-1]


def _daily_chart(bars: pd.DataFrame) -> None:
    daily = an.daily_chart_data(bars)
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=daily["day"], open=daily["open"], high=daily["high"], low=daily["low"], close=daily["close"], name="Daily bar",
        increasing={"line": {"color": theme.SERIES[2], "width": 1}, "fillcolor": theme.SERIES[2]},
        decreasing={"line": {"color": theme.LOSS, "width": 1}, "fillcolor": theme.LOSS}))
    fig.add_trace(go.Scatter(x=daily["day"], y=daily["average"], mode="lines", name="20-day average",
                             line={"color": theme.SERIES[0], "width": 2},
                             hovertemplate="%{x|%d %b}: average %{y:.2f}<extra></extra>"))
    fig.update_layout(xaxis_rangeslider_visible=False)
    st.markdown("**Last 90 trading days (the last bar is today, unfinished)**")
    st.plotly_chart(theme.style_figure(fig, 360, "Price (USD)", legend=True), width="stretch", key="analysis_daily")


def _context_table(paths: da.Paths, snap: an.Snapshot) -> None:
    st.subheader("What the research says about conditions like these")
    st.caption("Each strategy's recorded trades on the development period that were taken in the same condition as "
               "now. Fewer than 30 trades, or a 95% range that crosses zero, means the evidence says little.")
    groups = c.groups(paths)
    rows = []
    for name, module in sorted(APPROVED_STRATEGIES.items()):
        group = insights.latest_validation(groups, f"{name} v{module.VERSION}")
        dev = insights.development_run(group) if group else None
        labelled = _labelled(dev["experiment_id"], dev["dataset_id"], str(paths.data_root),
                             str(paths.report_dir)) if dev else None
        rows += an.research_context(labelled, snap, name)
    if not rows:
        theme.empty_state("No research to compare with", "Run a full validation of a strategy first.")
        return
    st.dataframe(pd.DataFrame([{
        "Strategy": r["strategy"], "Condition": r["condition"] + (f" ({r['note']})" if r["note"] else ""),
        "Now": r["now"], "Past trades": r["trades"],
        "Win rate": theme.pct(r["win_rate"], ratio=True) if r["win_rate"] is not None else "—",
        "Average R": theme.num(r["mean_r"], 3) if r["mean_r"] is not None else "—",
        "95% range (R)": f"{r['ci_low']:+.2f} to {r['ci_high']:+.2f}" if r["ci_low"] is not None else "—",
        "Evidence": ("enough trades" if r["enough"] else "too few trades")
        + ("" if r["ci_low"] is None or r["ci_low"] > 0 or r["ci_high"] < 0 else ", range crosses zero"),
    } for r in rows]), hide_index=True, width="stretch")


def page_analysis(paths: da.Paths) -> None:
    theme.page_header("Market analysis", "Today's gold market measured exactly as the research measures it: trend, "
                                         "volatility and time. A description, not a trade signal.")
    row = _latest_dataset(paths)
    if row is None:
        theme.empty_state("No price history yet", "Import an M15 export first; live prices then continue it.")
        return
    research = _research_bars(row["dataset_id"], str(paths.data_root))
    research = research[research["time_utc"] >= research["time_utc"].max() - pd.Timedelta(days=HISTORY_DAYS)]
    store = _store(paths)
    status = feed_status(store) if store is not None else None
    live = store.bars(since=research["time_utc"].min()) if store is not None else pd.DataFrame(columns=an.PRICE_COLUMNS)
    joined = an.combine_bars(research, live)
    snap = an.snapshot(joined.bars, now=pd.Timestamp.now(tz="UTC") if status and status.usable else None)

    if status is None or not status.usable:
        state = "NO FEED" if status is None or status.state == "NO FEED" else "STALE"
        _banner(state, f"Not live: this analysis describes the market as of {snap.as_of:%d %b %Y %H:%M} UTC, the end "
                       "of the newest bar available. Connect MT5 on the Live market page for live figures.")
    else:
        _banner("LIVE", f"Live: figures as of {snap.as_of:%d %b %H:%M} UTC. {status.message}")

    vol_value = f"{snap.vol_percentile:.0%} of past year" if snap.vol_percentile is not None else "—"
    theme.kpi_row([
        ("Last price", theme.num(snap.last_price, 2), f"Close of the newest finished 15-minute bar"),
        ("Trend", snap.trend_text, f"{snap.trend_strength:+.2f} daily ATRs from the 20-day average"
         if snap.trend_strength is not None else "needs 20 completed days"),
        ("Volatility", snap.volatility_label, vol_value),
        ("Today so far", f"{snap.today_range_vs_atr:.2f} × a typical day" if snap.today_range_vs_atr is not None else "—",
         "Range of the unfinished day, in daily ATRs"),
    ])
    for line in an.describe(snap):
        st.markdown(f"- {theme.esc(line)}")
    st.caption(f"Clock now: {snap.weekday}, {snap.hour} London. Trend and volatility use completed days only (the "
               f"last one ended {snap.day_end:%d %b %H:%M} UTC); a day ends at 17:00 New York." if snap.day_end else "")
    _daily_chart(joined.bars)
    _context_table(paths, snap)

    st.subheader("Data used")
    gap = (f"{joined.gap_start:%d %b %H:%M} to {joined.gap_end:%d %b %H:%M} UTC: no bars, not filled in"
           if joined.gap_start is not None else "none")
    theme.rows([("Imported history", theme.esc(f"{row['dataset_id']}, to {joined.research_end:%d %b %Y %H:%M} UTC")),
                ("Live bars added", theme.esc(str(joined.live_bars_used))),
                ("Missing between history and live", theme.esc(gap))])
    theme.note("A description of the market, not advice. Trade opportunities (stage 6) are only ever taken from live, "
               "fresh data.")
