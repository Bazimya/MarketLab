"""What MarketLab actually did, from its stored records (PRODUCT_VISION.md section 12). No Streamlit here.

`activity(paths, since, now)` collects one table of events, newest first, with the columns time (UTC), area and
event. Each comes from a record some part of MarketLab wrote while working:

  Feed           per day: messages received from MT5, terminals, bars refused, calendar deliveries; and every
                 silence of FEED_SILENCE or more between two messages (MT5 off, the Mac asleep, a lost connection,
                 or the market closed: the record can't tell which, so the event says so)
  Research       the research engine's own activity log, and any job that failed or was abandoned; per day, the
                 research jobs finished and the experiments recorded
  Opportunities  each opportunity the first time the server's scan saw it
  Decisions      each approval or rejection
  Trades         each trade recorded in My trades, its close, and every correction
  Alerts         every phone alert sent or failed, and when its problem cleared (marketlab/alerts.py)
  Holdout        every holdout event (access, contamination, a new holdout)

Every database is opened read-only, so looking at this page never creates or changes anything. A missing
database or table just contributes no events. Nothing is estimated or filled in.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

FEED_SILENCE = pd.Timedelta(minutes=10)
COLUMNS = ["time", "area", "event"]
AREAS = ("Feed", "Research", "Opportunities", "Decisions", "Trades", "Alerts", "Holdout")


def _iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _read(path: Path, sql: str, params: tuple = ()) -> pd.DataFrame:
    """A read-only query; an empty frame when the file or a table doesn't exist."""
    path = Path(path)
    if not path.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame()
    finally:
        conn.close()


def _rows(frame: pd.DataFrame, area: str, time_col: str, text) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    times = pd.to_datetime(frame[time_col], utc=True)
    return [{"time": t, "area": area, "event": text(r)} for t, (_, r) in zip(times, frame.iterrows())]


def _duration(d: pd.Timedelta) -> str:
    minutes = int(d.total_seconds() // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    parts = ([f"{days} d"] if days else []) + ([f"{hours} h"] if hours else []) + ([f"{mins} min"] if mins or
                                                                                      not (days or hours) else [])
    return " ".join(parts)


def feed_events(live: Path, since: pd.Timestamp, now: pd.Timestamp) -> list[dict[str, Any]]:
    receipts = _read(live, "SELECT received_at, bars_refused, source, calendar_sent FROM receipts "
                           "WHERE received_at >= ? ORDER BY receipt_id", (_iso(since),))
    if receipts.empty:
        receipts = _read(live, "SELECT received_at, bars_refused FROM receipts WHERE received_at >= ? "
                               "ORDER BY receipt_id", (_iso(since),))       # a database from before script 1.10
    out: list[dict[str, Any]] = []
    if receipts.empty:
        return out
    t = pd.to_datetime(receipts["received_at"], utc=True)
    receipts = receipts.assign(t=t, day=t.dt.floor("D"))
    for day, g in receipts.groupby("day"):
        names = sorted({s or "unnamed" for s in g["source"]}) if "source" in g else ["unnamed"]
        text = (f"{len(g):,} messages from MT5 ({', '.join(names)}), {g['t'].min():%H:%M} to {g['t'].max():%H:%M}")
        refused = int((g["bars_refused"] > 0).sum())
        if refused:
            text += f"; {refused} carried refused bars"
        if "calendar_sent" in g and int((g["calendar_sent"] > 0).sum()):
            text += f"; calendar delivered {int((g['calendar_sent'] > 0).sum())} time(s)"
        out.append({"time": g["t"].max(), "area": "Feed", "event": text})
    gaps = receipts["t"].diff()
    for i in gaps[gaps >= FEED_SILENCE].index:
        start, end = receipts["t"][i - 1], receipts["t"][i]
        out.append({"time": end, "area": "Feed", "event": f"No message from MT5 for {_duration(end - start)} "
                                                          f"({start:%d %b %H:%M} to {end:%d %b %H:%M} UTC): MT5 off, "
                                                          "no connection, or the market closed"})
    last = receipts["t"].iloc[-1]
    if now - last >= FEED_SILENCE:
        out.append({"time": now, "area": "Feed", "event": f"No message from MT5 for {_duration(now - last)}, since "
                                                          f"{last:%d %b %H:%M} UTC (still silent)"})
    return out


def research_events(db: Path, since: pd.Timestamp) -> list[dict[str, Any]]:
    s = (_iso(since),)
    out = _rows(_read(db, "SELECT occurred_at, kind, message FROM research_activity WHERE occurred_at >= ?", s),
                "Research", "occurred_at", lambda r: r["message"])
    failed = _read(db, "SELECT e.occurred_at, e.event, e.message, j.kind, j.candidate_id FROM research_job_events e "
                       "JOIN research_jobs j ON j.job_id = e.job_id WHERE e.event IN ('failed', 'abandoned') "
                       "AND e.occurred_at >= ?", s)
    out += _rows(failed, "Research", "occurred_at",
                 lambda r: f"A {r['kind']} job for {r['candidate_id']} {r['event']}: {r['message'] or 'no message'}")
    finished = _read(db, "SELECT substr(occurred_at, 1, 10) AS day, COUNT(*) AS n, MAX(occurred_at) AS last "
                         "FROM research_job_events WHERE event = 'finished' AND occurred_at >= ? GROUP BY day", s)
    out += _rows(finished, "Research", "last", lambda r: f"{r['n']} research job(s) finished")
    experiments = _read(db, "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n, MAX(created_at) AS last, "
                            "SUM(status = 'failed') AS failed FROM experiments WHERE created_at >= ? GROUP BY day", s)
    out += _rows(experiments, "Research", "last",
                 lambda r: f"{r['n']} experiment(s) recorded" + (f", {int(r['failed'])} failed" if r["failed"] else ""))
    return out


def live_events(live: Path, since: pd.Timestamp) -> list[dict[str, Any]]:
    s = (_iso(since),)
    side = {"long": "BUY", "short": "SELL"}
    out = _rows(_read(live, "SELECT detected_at, strategy, version, direction, checks_passed FROM opportunities "
                            "WHERE detected_at >= ?", s), "Opportunities", "detected_at",
                lambda r: f"{r['strategy']} v{r['version']} {side.get(r['direction'], r['direction'])} signal seen; "
                          f"live-data checks {'passed' if r['checks_passed'] else 'failed'}")
    out += _rows(_read(live, "SELECT decided_at, strategy, direction, decision, reason, preparation_id FROM "
                             "trade_decisions WHERE decided_at >= ?", s), "Decisions", "decided_at",
                 lambda r: (f"Approved {r['strategy']} {side.get(r['direction'])} (ticket {int(r['preparation_id'])})"
                            if r["decision"] == "approved" else
                            f"Rejected {r['strategy']} {side.get(r['direction'])}: {r['reason']}"))
    out += _rows(_read(live, "SELECT recorded_at, trade_id, version, direction, lots, correction_reason FROM "
                             "trade_opens WHERE recorded_at >= ?", s), "Trades", "recorded_at",
                 lambda r: (f"Trade {r['trade_id']} recorded: {side.get(r['direction'])} {r['lots']:.2f} lots"
                            if r["version"] == 1 else
                            f"Trade {r['trade_id']} opening corrected: {r['correction_reason']}"))
    out += _rows(_read(live, "SELECT recorded_at, trade_id, version, exit_reason, correction_reason FROM "
                             "trade_closes WHERE recorded_at >= ?", s), "Trades", "recorded_at",
                 lambda r: (f"Trade {r['trade_id']} closed ({r['exit_reason']})" if r["version"] == 1 else
                            f"Trade {r['trade_id']} close corrected: {r['correction_reason']}"))
    out += _rows(_read(live, "SELECT at, event, text, detail FROM alerts WHERE at >= ?", s), "Alerts", "at",
                 lambda r: {"sent": f"Alert sent: {r['text']}", "failed": f"Alert failed ({r['detail']}): {r['text']}",
                            "cleared": "An alerted problem cleared"}[r["event"]])
    return out


def holdout_events(db: Path, since: pd.Timestamp) -> list[dict[str, Any]]:
    return _rows(_read(db, "SELECT occurred_at, event_type, holdout_start, holdout_end, reason FROM holdout_events "
                           "WHERE occurred_at >= ?", (_iso(since),)), "Holdout", "occurred_at",
                 lambda r: f"Holdout {r['holdout_start']} to {r['holdout_end']}: {r['event_type']} ({r['reason']})")


def activity(db: Path, live: Path, since: pd.Timestamp, now: pd.Timestamp) -> pd.DataFrame:
    rows = (feed_events(live, since, now) + research_events(db, since) + live_events(live, since)
            + holdout_events(db, since))
    if not rows:
        return pd.DataFrame(columns=COLUMNS)
    frame = pd.DataFrame(rows, columns=COLUMNS)
    return frame.sort_values("time", ascending=False, kind="stable").reset_index(drop=True)
