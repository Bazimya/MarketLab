"""Home page judgement (marketlab/ui/home.py) and the activity history (marketlab/ui/activity.py), from real stores."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from marketlab.instruments.model import InstrumentModel
from marketlab.live import approvals as ap
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live.feed import LiveStore
from marketlab.research.queue import ResearchQueue
from marketlab.timeutils import parse_server_timezone
from marketlab.ui import activity as act
from marketlab.ui import home

NOW = pd.Timestamp("2026-12-28 09:00", tz="UTC")
QUIET = dict(feed_state="LIVE", feed_message="", market_state="LIVE", calendar_received=True,
             research={"jobs_failed_today": 0, "awaiting_forward_test": 0}, supported=1, strategies=3)


def _facts(**kw) -> home.Facts:
    base = dict(QUIET)
    base.update(kw)
    return home.Facts(now=NOW, **base)


# --- what needs attention ------------------------------------------------------------------------------------------


def test_nothing_to_report_gives_an_empty_list_and_the_default_steps() -> None:
    assert home.attention(_facts()) == []
    assert [p for _, p in home.next_steps([])] == ["Research Centre", "Market analysis", "Trading results"]


def test_a_dead_feed_is_blocked_while_the_market_is_open_but_not_when_it_is_closed() -> None:
    items = home.attention(_facts(feed_state="STALE", feed_message="Last message 12 minutes ago.", market_state="LIVE"))
    assert [(i.level, i.page) for i in items] == [("blocked", "Live market")]
    assert "The live feed is STALE: Last message 12 minutes ago." in items[0].text
    assert home.attention(_facts(feed_state="STALE", market_state="MARKET CLOSED")) == []
    assert home.attention(_facts(feed_state="NO FEED", market_state=None))[0].level == "blocked"   # unknown: say it


def test_each_rule_and_the_order_blocked_then_action_then_note() -> None:
    f = _facts(old_scripts=["mac"], calendar_received=False, supported=0,
               research={"jobs_failed_today": 2, "awaiting_forward_test": 1},
               news=[(NOW + pd.Timedelta(minutes=90), "USD Nonfarm Payrolls"), (NOW + pd.Timedelta(hours=3), "later")],
               opportunities_now=[home.OpportunityNow("MLH-1", "long", False), home.OpportunityNow("MLH-2", "short",
                                                                                                    True)],
               open_without_stop=[4],
               approved_not_recorded=[NOW - pd.Timedelta(minutes=30), NOW - pd.Timedelta(minutes=29)])
    items = home.attention(f)
    levels = [home.ORDER[i.level] for i in items]
    assert levels == sorted(levels)              # blocked, then actions, then notes
    assert [(i.level, i.page) for i in items] == [
        ("blocked", "My trades"),                    # trade 4 has no stop
        ("warning", "Trade opportunities"),          # MLH-1 undecided; MLH-2 already decided: not listed
        ("warning", "My trades"),                    # one approval 30 min old; the 29-minute one is still in grace
        ("warning", "Live market"),                  # old script
        ("warning", "Research Centre"),              # failed jobs
        ("info", "Research Centre"),                 # awaiting forward test
        ("info", "Market analysis"),                 # payrolls in 90 minutes; the one in 3 hours is not mentioned
        ("info", "Strategies"),                      # no research support
    ]
    text = " ".join(i.text for i in items)
    assert "Trade(s) 4 have no stop" in text and "MLH-1 signalled a BUY" in text and "MLH-2" not in text
    assert "1 approved ticket(s)" in text and "on: mac" in text and "2 research job(s) failed" in text
    assert "10:30 UTC: USD Nonfarm Payrolls" in text and "later" not in text
    assert "No economic calendar" not in text    # the old script explains a missing calendar already
    steps = home.next_steps(items)
    assert steps[0] == ("Record the stop loss of every open trade", "My trades")
    assert steps[1] == ("Decide on the MLH-1 BUY before its entry window closes", "Trade opportunities")
    assert len(steps) == 4 and [p for _, p in steps].count("My trades") == 2       # two different actions there


def test_the_calendar_and_research_notes() -> None:
    assert [i.text for i in home.attention(_facts(calendar_received=False))] == [
        "No economic calendar has arrived from MT5 yet."]
    assert "hasn't run yet" in home.attention(_facts(research=None))[0].text
    assert home.attention(_facts(supported=0, strategies=0)) == []            # no strategies: nothing to claim


# --- activity --------------------------------------------------------------------------------------------------------


UTC = parse_server_timezone("Etc/UTC")


def _message(store: LiveStore, at: pd.Timestamp, bid: float, source: str = "mac", calendar: bool = False) -> None:
    bar = int((at.floor("15min") - pd.Timedelta(minutes=15)).value // 10**9)
    msg = {"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "source": source,
           "bars": [[bar, 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]],
           "quote": {"bid": bid, "ask": bid + 0.2, "server_time": int(at.timestamp())}}
    if calendar:                               # one high-importance event, times in server seconds (UTC clock here)
        msg["calendar"] = [{"id": 1, "event": 840030016, "time": int(at.timestamp()), "currency": "USD",
                            "mode": "CALENDAR_TIMEMODE_DATETIME", "importance": "CALENDAR_IMPORTANCE_HIGH",
                            "name": "Nonfarm Payrolls", "actual": None, "forecast": 165.0, "previous": 150.0,
                            "revision": 0}]
    store.accept_message(msg, UTC, now=at)


def test_feed_activity_per_day_with_silences(tmp_path: Path) -> None:
    live = tmp_path / "live.sqlite"
    store = LiveStore(live)
    t0 = pd.Timestamp("2026-12-28 07:00", tz="UTC")
    for k in range(3):
        _message(store, t0 + pd.Timedelta(seconds=5 * k), 2100 + k, calendar=k == 0)
    _message(store, t0 + pd.Timedelta(minutes=40), 2104)                       # 39 min 50 s of silence before it
    _message(store, t0 + pd.Timedelta(minutes=49, seconds=59), 2105)          # 9 min 59 s: not a silence
    events = act.feed_events(live, t0 - pd.Timedelta(hours=1), t0 + pd.Timedelta(minutes=55))
    texts = [e["event"] for e in events]
    assert texts[0] == "5 messages from MT5 (mac), 07:00 to 07:49; calendar delivered 1 time(s)"
    silences = [t for t in texts if t.startswith("No message")]
    assert silences == ["No message from MT5 for 39 min (28 Dec 07:00 to 28 Dec 07:40 UTC): MT5 off, no connection, "
                        "or the market closed"]
    still = act.feed_events(live, t0 - pd.Timedelta(hours=1), t0 + pd.Timedelta(hours=3))
    assert still[-1]["event"] == "No message from MT5 for 2 h 10 min, since 28 Dec 07:49 UTC (still silent)"


def test_silence_boundary_is_exactly_ten_minutes(tmp_path: Path) -> None:
    live = tmp_path / "live.sqlite"
    store = LiveStore(live)
    t0 = pd.Timestamp("2026-12-28 07:00", tz="UTC")
    _message(store, t0, 2100)
    _message(store, t0 + act.FEED_SILENCE, 2101)
    texts = [e["event"] for e in act.feed_events(live, t0 - pd.Timedelta(hours=1), t0 + act.FEED_SILENCE)]
    assert any(t.startswith("No message from MT5 for 10 min (") for t in texts)


def test_live_and_research_activity_from_real_records(tmp_path: Path) -> None:
    live, db = tmp_path / "live.sqlite", tmp_path / "db.sqlite"
    gold = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 100.0, 0.01, "USD", "test")
    signal = pd.Timestamp("2026-12-28 07:45", tz="UTC")
    o = op.Opportunity("MLH-1", "0.1", "S1", "long", signal, signal + op.BAR, 2000.2, 1995.0, 2010.0, None, "t")
    op.OpportunityLog(live).record([o], {"MLH-1": op.standing("PASS", None)}, [], NOW)
    ap.DecisionLog(live).reject(o, "News or market conditions", "", NOW)
    book = j.Journal(live)
    tid = book.record_open(j.OpenRecord("long", NOW, 2000.3, 0.2, 1995.0, 2010.0), gold, NOW)
    book.record_open(j.OpenRecord("long", NOW, 2000.4, 0.2, 1995.0, 2010.0), gold, NOW, trade_id=tid, reason="typo")
    queue = ResearchQueue(db, clock=lambda: (NOW - pd.Timedelta(hours=2)).to_pydatetime())   # older than the rest
    queue.log("cycle", "Research cycle: 3 candidates screened")
    events = act.activity(db, live, NOW - pd.Timedelta(days=1), NOW + pd.Timedelta(minutes=1))
    got = set(zip(events["area"], events["event"]))
    assert ("Opportunities", "MLH-1 v0.1 BUY signal seen; live-data checks passed") in got
    assert ("Decisions", "Rejected MLH-1 BUY: News or market conditions") in got
    assert ("Trades", f"Trade {tid} recorded: BUY 0.20 lots") in got
    assert ("Trades", f"Trade {tid} opening corrected: typo") in got
    assert ("Research", "Research cycle: 3 candidates screened") in got
    assert events["time"].is_monotonic_decreasing and events["area"].iloc[-1] == "Research"     # newest first
    assert act.activity(db, live, NOW + pd.Timedelta(days=2), NOW + pd.Timedelta(days=2)).empty   # outside the period


def test_activity_never_creates_or_changes_a_database(tmp_path: Path) -> None:
    live, db = tmp_path / "live.sqlite", tmp_path / "db.sqlite"
    assert act.activity(db, live, NOW - pd.Timedelta(days=7), NOW).empty
    assert not live.exists() and not db.exists()
    sqlite3.connect(db).close()                                                # an empty database: no tables
    before = db.read_bytes()
    assert act.activity(db, live, NOW - pd.Timedelta(days=7), NOW).empty
    assert db.read_bytes() == before


@pytest.mark.parametrize("minutes, text", [(0, "0 min"), (59, "59 min"), (60, "1 h"), (61, "1 h 1 min"),
                                           (24 * 60 + 5, "1 d 5 min")])
def test_durations(minutes: int, text: str) -> None:
    assert act._duration(pd.Timedelta(minutes=minutes)) == text


def test_plain_summary_of_an_opportunity() -> None:
    from marketlab.ui.views_opportunities import plain_summary

    signal = pd.Timestamp("2026-12-28 07:45", tz="UTC")
    sell = op.Opportunity("MLH-3", "0.1", "S", "short", signal, signal + op.BAR, 2000.0, 2004.5, None, None, "t")
    assert plain_summary(sell, op.standing("PASS", None)) == (
        "MLH-3's rules say sell gold now, with a stop loss at 2004.50 (4.50 USD per ounce from the signal close), no "
        "fixed target. The research supports this strategy.")
    buy = op.Opportunity("MLH-1", "0.1", "B", "long", signal, signal + op.BAR, 2000.0, 1995.0, 2010.0,
                         pd.Timestamp("2026-12-28 16:30", tz="UTC"), "t")
    text = plain_summary(buy, op.standing(None, None))
    assert "take profit at 2010.00, and close by 16:30 London (16:30 UTC) at the latest." in text
    assert text.endswith("(verdict: untested), so this is what its rules say, not a recommendation.")
