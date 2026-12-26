"""Market analysis page: today's gold market in the research's own terms, across timeframes, with key levels, and
what the research says about conditions like these. Presentation only; the analysis is in marketlab/live/analysis.py
and marketlab/live/intelligence.py. Not a signal."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.config import load_config
from marketlab.live import analysis as an
from marketlab.live import intelligence as it
from marketlab.research import insights
from marketlab.research.conditions import STRONG_TREND
from marketlab.strategies import APPROVED_STRATEGIES
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import theme
from marketlab.ui.views_insights import _labelled
from marketlab.timeutils import parse_server_timezone
from marketlab.ui.views_live import combined_history, market_banner, market_hours

TF_NAMES = {"M15": "15 minutes", "H1": "1 hour", "H4": "4 hours", "D1": "Daily"}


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


def _condition(intel: it.Intelligence) -> None:
    st.subheader(f"Market condition: {intel.condition.label}")
    for reason in intel.condition.reasons:
        st.markdown(f"- {theme.esc(reason)}")
    st.caption(f"Fixed rules, checked in this order: Volatile when the hourly ATR is above "
               f"{it.VOLATILE_PERCENTILE:.0%} of the previous {it.VOL_LOOKBACK} hours; Trending when the H4 and daily "
               f"directions agree, at least one is {STRONG_TREND:g} ATR or more from its average and the H4 swings "
               f"point the same way; Ranging when H4 is within {it.RANGE_STRENGTH} ATR of its average with no clear "
               "swings; otherwise Mixed. A description of now, not tested as a forecast and not a trade signal.")


def _timeframes(intel: it.Intelligence) -> None:
    st.subheader("Timeframes")
    rows = []
    for tf in it.TIMEFRAMES:
        v = intel.views[tf]
        forming = (f"started {v.forming_start:%d %b %H:%M} UTC, {v.forming_bars} × 15 min so far"
                   if v.forming_start is not None else "none")
        rows.append({
            "Timeframe": TF_NAMES[tf],
            "Last finished bar ends (UTC)": f"{v.last_end:%d %b %H:%M}" if v.last_end is not None else "—",
            "Direction": v.direction, "Strength (ATR)": f"{v.strength:+.2f}" if v.strength is not None else "—",
            "Volatility": v.volatility, "Swing structure": v.structure,
            "Bar forming now": forming,
            "Short bars": str(v.incomplete_bars) if tf in ("H1", "H4") else "—",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"Built from finished 15-minute bars only; H1 and H4 follow the broker-server clock as MT5 draws them, "
               f"daily bars end 17:00 New York as in the research. Direction = last close against the 20-bar average, "
               f"in ATR(14). Swing structure compares the last two confirmed swing highs and lows (a swing needs "
               f"{it.SWING_BARS} finished bars on each side, so it is known {it.SWING_BARS} bars late). Short bars were "
               "built from fewer 15-minute bars than a full bar has: mostly the broker's daily break, otherwise "
               "missing data. Missing bars are never filled in.")
    with st.expander("Swing structure in words"):
        for tf in it.TIMEFRAMES:
            st.markdown(f"- **{TF_NAMES[tf]}**: {theme.esc(intel.views[tf].structure_text)}")


def _levels(intel: it.Intelligence) -> None:
    st.subheader("Key levels near the price")
    if not intel.levels:
        theme.note("No levels yet: they need a finished previous day or confirmed swing points.")
        return
    st.dataframe(pd.DataFrame([{
        "Price": f"{l.price:.2f}", "Where": "above" if l.side == "above" else "below", "Level": l.name,
        "Distance (USD)": f"{l.distance:.2f}",
        "Distance (hourly ATRs)": f"{l.distance_atr:.2f}" if l.distance_atr is not None else "—",
    } for l in intel.levels]), hide_index=True, width="stretch")
    st.caption(f"The nearest levels above and below the last price {intel.price:.2f}: the previous finished day's and "
               "week's high and low, and confirmed H1 and H4 swing points. These are prices where the market turned "
               "before; MarketLab has not tested whether they matter in future.")


def _calendar(store, now: pd.Timestamp) -> None:
    st.subheader("Economic calendar")
    delivered = store.calendar_delivered_at() if store is not None else None
    if delivered is None:
        theme.note("Not received yet. It comes from MT5's own calendar once the MarketLab script in MT5 is version "
                   "1.10 or later (download it on the Live market page).")
        return
    cal = store.calendar()
    events = it.upcoming_events(cal, now)
    unknown = int(cal["time_utc"].isna().sum())
    if events.empty:
        theme.note("No moderate or high importance events from 12 hours ago to 48 hours ahead.")
    else:
        def value(x):
            return "—" if pd.isna(x) else f"{x:g}"
        st.dataframe(pd.DataFrame({
            "Time (UTC)": events["time_utc"].dt.strftime("%a %d %b %H:%M"),
            "London": events["time_utc"].dt.tz_convert("Europe/London").dt.strftime("%H:%M"),
            "Currency": events["currency"], "Event": events["name"], "Importance": events["importance"],
            "Time is": events["time_mode"], "Actual": events["actual"].map(value),
            "Forecast": events["forecast"].map(value), "Previous": events["previous"].map(value),
        }), hide_index=True, width="stretch")
    st.caption(f"From MT5's economic calendar (MetaQuotes), sent by your terminal; last received "
               f"{delivered:%d %b %H:%M} UTC. Shown as received; values are in the calendar's own units. "
               "High-importance events often move gold sharply, but MarketLab's strategies don't use the calendar "
               "and it has not been tested as a filter."
               + (f" {unknown} event(s) fell in a daylight-saving clock change and are not shown." if unknown else ""))


def page_analysis(paths: da.Paths) -> None:
    theme.page_header("Market analysis", "Today's gold market measured exactly as the research measures it: trend, "
                                         "volatility, structure, key levels and time. A description, not a trade "
                                         "signal.")
    history = combined_history(paths)
    if history is None:
        theme.empty_state("No price history yet", "Import an M15 export first; live prices then continue it.")
        return
    row, joined, store = history
    status = it.current_status(store, market_hours(paths))
    snap = an.snapshot(joined.bars, now=pd.Timestamp.now(tz="UTC") if status.live else None)
    market_banner(status)
    if not status.live:
        theme.note(f"Not live: everything below describes the market as of {snap.as_of:%d %b %Y %H:%M} UTC, the end "
                   "of the newest finished bar available.")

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
    try:
        clock = parse_server_timezone(load_config(paths.config_dir).sessions.broker_server_timezone)
        intel = it.analyse(joined.bars, clock, snap.as_of)
    except Exception as exc:
        c.show_error(exc, paths)
        intel = None
    if intel is not None:
        st.caption(f"Session: {intel.session} (the research engine's London-clock windows).")
        _condition(intel)
        _timeframes(intel)
        _levels(intel)
    _calendar(store, pd.Timestamp.now(tz="UTC"))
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
