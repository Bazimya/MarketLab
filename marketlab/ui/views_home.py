"""Dashboard (home page): what is happening in the market, what MarketLab is doing, and what needs the owner.

Presentation only. It reads the records other parts of MarketLab keep (the live feed, the research engine, the
opportunity log, decisions and the trade journal) and lets marketlab/ui/home.py decide what needs attention. Every
number is counted from a record; with nothing to report it says so.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import analysis as an
from marketlab.live import intelligence as it
from marketlab.live import opportunities as op
from marketlab.live import scanner
from marketlab.live.feed import LiveStore, feed_status
from marketlab.timeutils import parse_server_timezone
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import home
from marketlab.ui import theme
from marketlab.ui.views_live import combined_history, market_banner, market_hours

LEVEL_BADGE = {"blocked": ("Blocked", "blocked"), "warning": ("Action", "warning"), "info": ("Note", "neutral")}


def _attention(items: list[home.Item]) -> None:
    st.subheader("Needs your attention")
    if not items:
        theme.empty_state("Nothing needs you right now", "No warnings in the records: the feed, trades, decisions "
                                                         "and research all look as expected.")
        return
    for i, item in enumerate(items):
        label, style = LEVEL_BADGE[item.level]
        with st.container(border=True):
            left, right = st.columns([5, 1], vertical_alignment="center")
            left.markdown(f"{theme.badge(label, style)} {theme.esc(item.text)}", unsafe_allow_html=True)
            with right:
                c.go_button("Open", item.page, f"home_attention_{i}")


def _market(paths: da.Paths, now: pd.Timestamp, status: it.MarketStatus | None, store: LiveStore | None) -> None:
    st.subheader("The market")
    if status is not None:
        market_banner(status)
    history = combined_history(paths)
    if history is None:
        theme.empty_state("No price history yet", "Import an M15 export on the Import data page.")
        return
    _, joined, _ = history
    feed = feed_status(store, now=now) if store is not None else None
    snap = an.snapshot(joined.bars, now=now if status is not None and status.live else None)
    try:
        clock = parse_server_timezone(load_config(paths.config_dir).sessions.broker_server_timezone)
        intel = it.analyse(joined.bars, clock, snap.as_of)
    except Exception:
        intel = None
    price = (f"{feed.bid:.2f} / {feed.ask:.2f}" if feed is not None and feed.usable and feed.bid is not None
             else theme.num(snap.last_price, 2))
    theme.kpi_row([
        ("Gold (XAUUSD)", price, "bid / ask, live" if feed is not None and feed.usable else
         f"close of the bar ending {snap.as_of:%d %b %H:%M} UTC"),
        ("Condition", intel.condition.label if intel else "—", "trend, volatility and swings, by fixed rules"),
        ("Session", intel.session if intel else "—", "London clock"),
    ])
    if intel is not None:
        st.caption(intel.condition.reasons[0] if intel.condition.reasons else "")
    c.go_button("Full market analysis", "Market analysis", "home_analysis")


def _research_panel(research: dict | None, latest: list, supported: int | None, qualified: int) -> None:
    st.subheader("What MarketLab is researching")
    if research is None:
        theme.empty_state("The research engine hasn't run yet", "On the server it runs every 30 minutes by itself.")
        return
    theme.rows([
        ("Currently monitoring", "XAUUSD"),
        ("Research jobs running", str(research["jobs_running"])),
        ("New hypotheses today", str(research["new_today"])),
        ("Experiments today", str(research["jobs_finished_today"])),
        ("Candidates rejected (all time)", str(research["rejected"])),
        ("Awaiting further validation", str(research["awaiting_validation"] + research["awaiting_forward_test"])),
        ("Strategies with research support", "—" if supported is None else str(supported)),
        ("Qualified live opportunities now", str(qualified)),
    ])
    if latest:
        st.markdown("**Latest from the research engine**")
        for a in latest:
            st.markdown(f"- {pd.Timestamp(a['occurred_at']):%d %b %H:%M} UTC: {theme.esc(a['message'])}")
    c.go_button("Open the Research Centre", "Research Centre", "home_research")


def _strategies(standings: dict) -> None:
    st.subheader("Strategies")
    if not standings:
        theme.empty_state("No standings yet", "Import a dataset and run a validation.")
        return
    st.dataframe(pd.DataFrame([{
        "Strategy": name,
        "Research verdict": s.verdict or "untested",
        "From": s.source,
        "Research support": "yes" if s.supported else "no",
        "Out-of-sample check": s.out_of_sample or "not run",
    } for name, s in sorted(standings.items())]), hide_index=True, width="stretch")
    st.caption("Every approved strategy's frozen rules are watched on live prices and their signals are shown, but "
               "only a PASS verdict means the research supports trading it.")


def page_home(paths: da.Paths) -> None:
    theme.page_header("Dashboard", "What is happening in the market, what MarketLab is doing, and what needs you. "
                                   "Everything here is counted from stored records.", eyebrow="MarketLab")
    now = pd.Timestamp.now(tz="UTC")
    live = paths.live_dir / op.LOG_FILE
    store = LiveStore(live) if live.exists() else None
    status = it.current_status(store, market_hours(paths), now) if store is not None else None
    research, latest = home.research_overview(paths)
    try:
        standings = scanner.standings(paths)
    except Exception:
        standings = {}
    facts = home.gather(paths, now, store, status, research, standings)
    items = home.attention(facts)
    qualified = sum(1 for o in facts.opportunities_now if standings.get(o.strategy) and standings[o.strategy].supported)

    theme.kpi_row([
        ("Market", status.state if status else "unknown", status.headline if status else "no live data yet"),
        ("Live feed", facts.feed_state, "MT5 → MarketLab"),
        ("Opportunities now", str(len(facts.opportunities_now)), "in their 15-minute entry window"),
        ("Needs you", str(sum(1 for i in items if i.level != "info")), "blocked or action items"),
    ])
    _attention(items)
    left, right = st.columns([3, 2], gap="large")
    with left:
        _market(paths, now, status, store)
        _strategies(standings)
    with right:
        _research_panel(research, latest, facts.supported, qualified)
        st.subheader("What to review next")
        for i, (text, page) in enumerate(home.next_steps(items)):
            row_l, row_r = st.columns([4, 1], vertical_alignment="center")
            row_l.markdown(theme.esc(text))
            with row_r:
                c.go_button("Go", page, f"home_next_{i}")
        c.go_button("What MarketLab did (activity)", "Activity", "home_activity")
    theme.note(c.DISCLAIMER)
