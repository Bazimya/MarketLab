"""The home page's judgement: what needs the owner's attention, and what to look at next. No Streamlit here.

The page (views_home.py) reads the stored records into one `Facts`; `attention()` turns them into a short list
of items, most urgent first, each naming the page that deals with it; `next_steps()` turns that list into what to
review next. Every item comes from a recorded fact. Nothing is invented to make the page look busy: with nothing
to report the list is empty and the page says so.

Levels: "blocked" stops something working (no prices while the market is open, a trade with no stop), "warning" asks
for an action soon (an opportunity in its entry window, an old feed script), "info" is worth knowing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

ORDER = {"blocked": 0, "warning": 1, "info": 2}       # the order attention() keeps
NEWS_HOURS = 2                               # high-importance news this close is mentioned
RECORD_GRACE = pd.Timedelta(minutes=30)      # an approved ticket not recorded as a trade after this is mentioned


@dataclass(frozen=True)
class Item:
    level: str
    text: str
    page: str
    step: str = ""              # what to do, as a short line for "what to review next"
    key: str = ""               # stable while the same thing is wrong: an alert is sent once per key (alerts.py)
    alert: str = ""             # the phone-alert text: no prices, balances or account details; "" = no alert


@dataclass
class OpportunityNow:
    strategy: str
    direction: str
    decided: bool
    setup_id: str = ""


@dataclass
class Facts:
    now: pd.Timestamp
    feed_state: str
    feed_message: str
    market_state: Optional[str] = None               # from intelligence.market_status; None: not known
    old_scripts: list[str] = field(default_factory=list)          # terminals sending with a script before 1.10
    calendar_received: bool = False
    news: list[tuple[pd.Timestamp, str]] = field(default_factory=list)   # high importance, exact time, ahead
    research: Optional[dict] = None                  # engine.overview(); None: the engine hasn't run
    supported: Optional[int] = None                  # strategies whose latest research verdict is PASS
    strategies: int = 0
    opportunities_now: list[OpportunityNow] = field(default_factory=list)   # in their entry window
    open_without_stop: list[int] = field(default_factory=list)
    approved_not_recorded: list[pd.Timestamp] = field(default_factory=list)  # when each was approved


def attention(f: Facts) -> list[Item]:
    items: list[Item] = []
    closed = f.market_state == "MARKET CLOSED"
    if f.feed_state != "LIVE" and not closed:
        items.append(Item("blocked", f"The live feed is {f.feed_state}: {f.feed_message} Without fresh prices no "
                                     "opportunity can be found.", "Live market",
                          "Get the live feed working again (is MT5 running?)", "feed",
                          "The live feed has stopped while the market is open. Is MT5 running?"))
    if f.open_without_stop:
        items.append(Item("blocked", "Trade(s) " + ", ".join(str(t) for t in f.open_without_stop) + " have no stop "
                                     "loss recorded, so their risk has no limit and no new trade can be approved.",
                          "My trades", "Record the stop loss of every open trade",
                          "no-stop:" + ",".join(str(t) for t in f.open_without_stop),
                          "An open trade has no stop loss recorded."))
    for o in f.opportunities_now:
        if not o.decided:
            side = "BUY" if o.direction == "long" else "SELL"
            items.append(Item("warning", f"{o.strategy} signalled a {side} that is in its 15-minute entry window now: "
                                         "review it and approve or reject it.", "Trade opportunities",
                          f"Decide on the {o.strategy} {side} before its entry window closes",
                          f"opportunity:{o.strategy}:{o.setup_id}",
                          "A trade opportunity is in its entry window now and waits for your decision."))
    late = [t for t in f.approved_not_recorded if f.now - t >= RECORD_GRACE]
    if late:
        items.append(Item("warning", f"{len(late)} approved ticket(s) are not recorded as trades. If you placed the "
                                     "order in MT5, record it in My trades; the account limits only know recorded "
                                     "trades.", "My trades", "Record the trades you placed from approved tickets",
                          f"unrecorded:{len(late)}", "An approved ticket is not recorded as a trade yet."))
    if f.old_scripts:
        items.append(Item("warning", "MT5 feed script older than 1.10 on: " + ", ".join(f.old_scripts) + ". Install "
                                     "1.10 from the Live market page; it adds the economic calendar.", "Live market",
                          "Install feed script 1.10 in MT5"))
    if f.research is not None and f.research.get("jobs_failed_today"):
        items.append(Item("warning", f"{f.research['jobs_failed_today']} research job(s) failed today. The engine "
                                     "retries them; the Research Centre shows why.", "Research Centre",
                          "See why research jobs failed", f"research-failed:{f.now:%Y-%m-%d}",
                          "Research jobs failed today."))
    if f.research is None:
        items.append(Item("info", "The research engine hasn't run yet. On the server it runs every 30 minutes.",
                          "Research Centre"))
    elif f.research.get("awaiting_forward_test"):
        items.append(Item("info", f"{f.research['awaiting_forward_test']} candidate(s) passed validation and now "
                                  "wait for their forward test on new live data.", "Research Centre"))
    soon = [(t, name) for t, name in f.news if f.now <= t <= f.now + pd.Timedelta(hours=NEWS_HOURS)]
    for t, name in soon:
        items.append(Item("info", f"High-importance news at {t:%H:%M} UTC: {name}. Gold often moves sharply "
                                  "around it.", "Market analysis"))
    if not f.calendar_received and not f.old_scripts:
        items.append(Item("info", "No economic calendar has arrived from MT5 yet.", "Market analysis"))
    if f.supported == 0 and f.strategies:
        items.append(Item("info", "No strategy has research support yet, so no opportunity is a recommendation and "
                                  "none should be traded with real money.", "Strategies"))
    return items                 # appended most urgent first: blocked, then actions, then notes (a test checks)


DEFAULT_STEPS = [("See what the research engine is testing and has found", "Research Centre"),
                 ("Look at today's market: condition, levels and news", "Market analysis"),
                 ("Check how your recorded trades followed their plans", "Trading results")]


def next_steps(items: list[Item], limit: int = 4) -> list[tuple[str, str]]:
    """Pages to visit, the urgent ones first, each once."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if item.step and item.step not in {t for t, _ in out}:     # notes have no step
            out.append((item.step, item.page))
            seen.add(item.page)
    for text, page in DEFAULT_STEPS:
        if page not in seen:
            out.append((text, page))
            seen.add(page)
    return out[:limit]


# --- gathering the facts from the records (used by the home page and by the alert check) ------------------------------


def _read(path, sql: str):
    from marketlab.ui.activity import _read as read
    return read(path, sql)


def engine_tables_exist(db_path) -> bool:
    """Read-only check, so looking never creates the research tables."""
    found = _read(db_path, "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'research_jobs'")
    return not found.empty


def research_overview(paths):
    """(overview, latest activity) of the research engine, or (None, []) before its first cycle."""
    from marketlab.config import load_config
    from marketlab.research import engine
    from marketlab.research.queue import ResearchQueue

    try:
        plan = load_config(paths.config_dir).research.automated_research
    except Exception:
        return None, []
    if plan is None or not engine_tables_exist(paths.db_path):
        return None, []
    queue = ResearchQueue(paths.db_path)
    return (engine.overview(queue, plan.schedule.max_attempts, plan.multiple_testing.validation_budget),
            queue.activity(3))


def opportunities_now(live, now: pd.Timestamp) -> list[OpportunityNow]:
    """Recorded opportunities (data checks passed) whose 15-minute entry window is open at `now`."""
    from marketlab.live.opportunities import BAR

    found = _read(live, "SELECT strategy, setup_id, direction, entry_time FROM opportunities WHERE checks_passed = 1")
    if found.empty:
        return []
    decided = _read(live, "SELECT strategy, setup_id FROM trade_decisions")
    keys = set(zip(decided["strategy"], decided["setup_id"])) if not decided.empty else set()
    start = pd.to_datetime(found["entry_time"], utc=True)
    window = (start <= now) & (now < start + BAR)
    return [OpportunityNow(r["strategy"], r["direction"], (r["strategy"], r["setup_id"]) in keys, r["setup_id"])
            for _, r in found[window].iterrows()]


SCRIPT_VERSION = "1.10"


def script_version(text) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in (text or "0").split("."))
    except ValueError:
        return (0,)


def gather(paths, now: pd.Timestamp, store, status, research: Optional[dict], standings: dict) -> Facts:
    """Every fact attention() needs, from the stored records. `store` is the LiveStore (None without live data)."""
    from marketlab.live import approvals as ap
    from marketlab.live import journal as j
    from marketlab.live.feed import feed_status
    from marketlab.live.opportunities import LOG_FILE

    live = paths.live_dir / LOG_FILE
    feed = feed_status(store, now=now) if store is not None else None
    f = Facts(now=now, feed_state=feed.state if feed else "NO FEED",
              feed_message=feed.message if feed else "No data has arrived from MT5 yet.",
              market_state=status.state if status else None, research=research,
              supported=sum(1 for s in standings.values() if s.supported) if standings else None,
              strategies=len(standings), opportunities_now=opportunities_now(live, now))
    if store is not None:
        sent = store.sources(now - pd.Timedelta(days=7))
        f.old_scripts = [r["source"] or "unnamed terminal" for _, r in sent.iterrows()
                         if script_version(r["script_version"]) < script_version(SCRIPT_VERSION)]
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
