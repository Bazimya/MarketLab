"""Dashboard (home page): what is happening in the market, what MarketLab is doing, and what needs the owner.

Presentation only. It reads the records other parts of MarketLab keep (the live feed, the research engine, the
opportunity log, decisions and the trade journal) and lets marketlab/ui/home.py decide what needs attention. Every
number is counted from a record; with nothing to report it says so.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from marketlab.config import load_config
from marketlab.live import analysis as an
from marketlab.live import approvals as ap
from marketlab.live import intelligence as it
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live import scanner
from marketlab.live.feed import LiveStore, feed_status
from marketlab.research import engine
from marketlab.research.queue import ResearchQueue
from marketlab.timeutils import parse_server_timezone
from marketlab.ui import activity as act
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import home
from marketlab.ui import theme
from marketlab.ui.views_live import SCRIPT_VERSION, _version, combined_history, market_banner, market_hours
from marketlab.ui.views_research_centre import _engine_tables_exist

LEVEL_BADGE = {"blocked": ("Blocked", "blocked"), "warning": ("Action", "warning"), "info": ("Note", "neutral")}


def _research(paths: da.Paths):
    """(overview, latest activity) of the research engine, or (None, []) before its first cycle."""
    try:
        plan = load_config(paths.config_dir).research.automated_research
    except Exception:
        return None, []
    if plan is None or not _engine_tables_exist(paths.db_path):
        return None, []
    queue = ResearchQueue(paths.db_path)
    return (engine.overview(queue, plan.schedule.max_attempts, plan.multiple_testing.validation_budget),
            queue.activity(3))


def _opportunities_now(live: Path, now: pd.Timestamp) -> list[home.OpportunityNow]:
    found = act._read(live, "SELECT strategy, setup_id, direction, entry_time FROM opportunities WHERE checks_passed = 1")
    if found.empty:
        return []
    decided = act._read(live, "SELECT strategy, setup_id FROM trade_decisions")
    keys = set(zip(decided["strategy"], decided["setup_id"])) if not decided.empty else set()
    start = pd.to_datetime(found["entry_time"], utc=True)
    window = (start <= now) & (now < start + op.BAR)
    return [home.OpportunityNow(r["strategy"], r["direction"], (r["strategy"], r["setup_id"]) in keys)
            for _, r in found[window].iterrows()]


def _facts(paths: da.Paths, now: pd.Timestamp, store: LiveStore | None, status: it.MarketStatus | None,
           research: dict | None, standings: dict) -> home.Facts:
    live = paths.live_dir / op.LOG_FILE
    feed = feed_status(store, now=now) if store is not None else None
    f = home.Facts(now=now, feed_state=feed.state if feed else "NO FEED",
                   feed_message=feed.message if feed else "No data has arrived from MT5 yet.",
                   market_state=status.state if status else None, research=research,
                   supported=sum(1 for s in standings.values() if s.supported) if standings else None,
                   strategies=len(standings), opportunities_now=_opportunities_now(live, now))
    if store is not None:
        sent = store.sources(now - pd.Timedelta(days=7))
        f.old_scripts = [r["source"] or "unnamed terminal" for _, r in sent.iterrows()
                         if _version(r["script_version"]) < _version(SCRIPT_VERSION)]
        f.calendar_received = store.calendar_delivered_at() is not None
        if f.calendar_received:
            cal = store.calendar(now, now + pd.Timedelta(hours=24))
            high = cal[(cal["importance"] == "high") & (cal["time_mode"] == "exact") & cal["time_utc"].notna()]
            f.news = [(r["time_utc"], f"{r['currency']} {r['name']}") for _, r in high.iterrows()]
        trades = j.Journal(live).trades()
        f.open_without_stop = [int(t["trade_id"]) for _, t in trades.iterrows()
                               if pd.isna(t.get("closed_at")) and pd.isna(t.get("stop"))] if not trades.empty else []
        decisions = ap.DecisionLog(live).entries()
        linked = set(trades["preparation_id"].dropna().astype(int)) if not trades.empty else set()
        approved = decisions[decisions["decision"] == ap.APPROVED] if not decisions.empty else decisions
        f.approved_not_recorded = [r["decided_at"] for _, r in approved.iterrows()
                                   if int(r["preparation_id"]) not in linked]
    return f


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
    research, latest = _research(paths)
    try:
        standings = scanner.standings(paths)
    except Exception:
        standings = {}
    facts = _facts(paths, now, store, status, research, standings)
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
