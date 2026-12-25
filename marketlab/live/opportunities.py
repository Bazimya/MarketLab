"""Trade-opportunity detection (stage 6): the approved strategies' own signals, found in LIVE data only.

What this file does
-------------------
1. `data_checks()` decides whether live data may be used at all. All three must hold, or nothing found is
   presented as an opportunity:
     - the MT5 feed is LIVE (fresh within a minute),
     - the agreement check passes (the live bars are the same data the strategies were tested on),
     - there is no hole between the imported history and the live bars.
2. `detect()` runs each approved strategy's FROZEN signal code, unchanged, on the imported history continued by
   live bars, and keeps only signals whose signal bar came from the live feed. Experimental versions are never
   used: only APPROVED_STRATEGIES.
3. `OpportunityLog` keeps every opportunity the first time it is seen, with the moment it was seen, in an
   append-only table. A timer on the server scans every minute, so the record does not depend on anyone having
   the page open; the honest record later stages need cannot be cherry-picked.

Timing (CLAUDE.md Rule 4): a signal bar is known only when it closes. The research enters at the OPEN of the next
bar, which is the same moment. So an opportunity's state is
     ENTRY NOW      the 15 minutes after the signal bar closed (the bar the research entered on is forming);
     ENTRY PASSED   later, before the strategy's time exit - entering now is not what was tested;
     ENDED          the time exit has passed.

What it deliberately does not do: no position size (stage 7), no orders, and no win/loss result for any live
opportunity. Live data from 2026-12-23 falls in the reserved final holdout (config/research.yaml), and a running
scoreboard of live results would be the final evaluation done piecemeal (docs/DECISIONS.md, stage 6).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import pandas as pd

from marketlab.live.analysis import Combined

BAR = pd.Timedelta(minutes=15)
RECENT = pd.Timedelta(hours=24)      # signals shown: those whose signal bar closed in the last day
ENTRY_NOW, ENTRY_PASSED, ENDED = "ENTRY NOW", "ENTRY PASSED", "ENDED"
LOG_FILE = "live.sqlite"             # the same database as the live bars


# --- may live data be used? ----------------------------------------------------------------------------------------


def data_checks(feed_usable: bool, feed_message: str, agreement_verdict: Optional[str],
                combined: Combined) -> list[str]:
    """Problems that stop live data being used. Empty list: all checks pass."""
    problems = []
    if not feed_usable:
        problems.append(f"The MT5 feed is not live: {feed_message}")
    if agreement_verdict is None:
        problems.append("The live bars can't be compared with the imported history yet (no shared bars), so they "
                        "are not known to be the same data the strategies were tested on.")
    elif agreement_verdict != "PASS":
        problems.append("The agreement check fails: the live bars differ from the data the strategies were tested on.")
    if combined.gap_start is not None:
        problems.append(f"Bars are missing between the imported history and the live feed "
                        f"({combined.gap_start:%d %b %H:%M} to {combined.gap_end:%d %b %H:%M} UTC), so the strategies "
                        "would be computed on incomplete history. Restart MT5 so the script back-fills them.")
    return problems


# --- the research standing of each strategy ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Standing:
    verdict: Optional[str]           # PASS / FAIL / INCONCLUSIVE / INVALID, or None when never tested
    source: str                      # which test the verdict comes from
    out_of_sample: Optional[str] = None   # verdict of the fixed out-of-sample check, when it was run
    out_of_sample_check: str = ""         # that check's name

    @property
    def supported(self) -> bool:
        """Only a PASS means the research supports the strategy; anything else is said plainly."""
        return self.verdict == "PASS"

    @property
    def warning(self) -> Optional[str]:
        """Shown with every signal of a strategy that FAILED the out-of-sample check (owner decision 2026-12-24)."""
        if self.out_of_sample != "FAIL":
            return None
        return (f"Warning: this strategy FAILED the {self.out_of_sample_check or 'out-of-sample check'}. On older "
                "data it was never built or validated on, it did not meet the fixed criteria. Treat its signals with "
                "extra caution.")

    @property
    def record_source(self) -> str:
        """What is kept with each recorded opportunity: the verdict's source, plus the warning shown, if any."""
        if self.warning is None:
            return self.source
        return f"{self.source}; out-of-sample check FAIL ({self.out_of_sample_check or 'out-of-sample check'})"


def standing(validation_verdict: Optional[str], holdout_verdict: Optional[str],
             out_of_sample_verdict: Optional[str] = None, out_of_sample_check: str = "") -> Standing:
    """The final holdout evaluation, where there is one, outranks validation: it is the later, stricter test.

    The out-of-sample check never changes the verdict; it only adds a warning when it FAILED.
    """
    extra = {"out_of_sample": out_of_sample_verdict, "out_of_sample_check": out_of_sample_check}
    if holdout_verdict is not None:
        return Standing(holdout_verdict, "final holdout evaluation", **extra)
    if validation_verdict is not None:
        return Standing(validation_verdict, "validation", **extra)
    return Standing(None, "never tested", **extra)


# --- detection ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Opportunity:
    strategy: str
    version: str
    setup_id: str
    direction: str                   # long / short
    signal_time: pd.Timestamp        # open of the signal bar (UTC)
    entry_time: pd.Timestamp         # close of the signal bar = open of the bar the research enters on
    signal_close: float              # the price the strategy's stop and target were measured from
    stop: float
    target: Optional[float]
    exit_at: Optional[pd.Timestamp]
    explanation: str

    @property
    def risk(self) -> float:
        """Distance from the signal close to the stop, in price (USD per ounce)."""
        return abs(self.signal_close - self.stop)

    @property
    def reward_risk(self) -> Optional[float]:
        if self.target is None or self.risk == 0:
            return None
        return abs(self.target - self.signal_close) / self.risk

    def state(self, now: pd.Timestamp) -> str:
        if self.exit_at is not None and now >= self.exit_at:
            return ENDED
        return ENTRY_NOW if now < self.entry_time + BAR else ENTRY_PASSED


def detect(combined: Combined, strategies: Mapping[str, Any], now: pd.Timestamp,
           recent: pd.Timedelta = RECENT) -> list[Opportunity]:
    """Signals of each approved strategy whose signal bar came from the live feed and closed within `recent`.

    `strategies` maps a name to a strategy module (NAME, VERSION, DEFAULT_PARAMS, generate). The frozen default
    parameters are always used. Bars that end after `now` are never given to a strategy.
    """
    bars = combined.bars[combined.bars["time_utc"] + BAR <= now].reset_index(drop=True)
    if bars.empty:
        return []
    source = bars.set_index("time_utc")["source"]
    closes = bars.set_index("time_utc")["close"]
    price = bars[["time_utc", "open", "high", "low", "close"]]
    found = []
    for name, module in sorted(strategies.items()):
        for p in module.generate(price, dict(module.DEFAULT_PARAMS)):
            entry_time = p.signal_time + BAR
            if source.get(p.signal_time) != "live" or entry_time < now - recent:
                continue
            found.append(Opportunity(
                strategy=name, version=str(module.VERSION), setup_id=p.setup_id, direction=p.direction,
                signal_time=p.signal_time, entry_time=entry_time, signal_close=float(closes[p.signal_time]),
                stop=float(p.stop_price), target=None if p.take_profit_price is None else float(p.take_profit_price),
                exit_at=p.exit_at, explanation=p.explanation))
    return sorted(found, key=lambda o: (o.entry_time, o.strategy), reverse=True)


# --- the append-only record ----------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (
    opportunity_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy         TEXT NOT NULL,
    version          TEXT NOT NULL,
    setup_id         TEXT NOT NULL,
    direction        TEXT NOT NULL,
    signal_time      TEXT NOT NULL,
    entry_time       TEXT NOT NULL,
    signal_close     REAL NOT NULL,
    stop             REAL NOT NULL,
    target           REAL,
    exit_at          TEXT,
    explanation      TEXT NOT NULL,
    research_verdict TEXT,
    research_source  TEXT NOT NULL,
    checks_passed    INTEGER NOT NULL,
    check_notes      TEXT NOT NULL,
    detected_at      TEXT NOT NULL,
    UNIQUE (strategy, version, setup_id)
);
CREATE TRIGGER IF NOT EXISTS opportunities_no_update BEFORE UPDATE ON opportunities
BEGIN SELECT RAISE(ABORT, 'opportunities are append-only'); END;
CREATE TRIGGER IF NOT EXISTS opportunities_no_delete BEFORE DELETE ON opportunities
BEGIN SELECT RAISE(ABORT, 'opportunities are append-only'); END;
"""


def _iso(t: Optional[pd.Timestamp]) -> Optional[str]:
    return None if t is None else pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class OpportunityLog:
    """Every opportunity, kept from the first time it was seen. Nothing is changed or removed afterwards."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def record(self, found: list[Opportunity], standings: Mapping[str, Standing], problems: list[str],
               now: pd.Timestamp) -> int:
        """Keep each opportunity not seen before. Returns how many were new."""
        new = 0
        with self._connect() as conn:
            for o in found:
                s = standings.get(o.strategy, Standing(None, "never tested"))
                cur = conn.execute(
                    "INSERT OR IGNORE INTO opportunities (strategy, version, setup_id, direction, signal_time, "
                    "entry_time, signal_close, stop, target, exit_at, explanation, research_verdict, research_source, "
                    "checks_passed, check_notes, detected_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (o.strategy, o.version, o.setup_id, o.direction, _iso(o.signal_time), _iso(o.entry_time),
                     o.signal_close, o.stop, o.target, _iso(o.exit_at), o.explanation, s.verdict, s.record_source,
                     int(not problems), " | ".join(problems), _iso(now)))
                new += cur.rowcount
        return new

    def entries(self) -> pd.DataFrame:
        with self._connect() as conn:
            frame = pd.read_sql_query("SELECT * FROM opportunities ORDER BY entry_time DESC, strategy", conn)
        for col in ("signal_time", "entry_time", "exit_at", "detected_at"):
            frame[col] = pd.to_datetime(frame[col], utc=True)
        return frame


# --- one scan, as the timer and the page both run it ----------------------------------------------------------------------


@dataclass
class Scan:
    now: pd.Timestamp
    problems: list[str]
    opportunities: list[Opportunity]
    new_records: int

    @property
    def usable(self) -> bool:
        return not self.problems

    def summary(self) -> dict[str, Any]:
        return {"now": _iso(self.now), "usable": self.usable, "problems": self.problems,
                "opportunities": [{**asdict(o), "state": o.state(self.now)} for o in self.opportunities],
                "new_records": self.new_records}


def scan(combined: Combined, strategies: Mapping[str, Any], standings: Mapping[str, Standing], feed_usable: bool,
         feed_message: str, agreement_verdict: Optional[str], now: pd.Timestamp,
         log: Optional[OpportunityLog] = None) -> Scan:
    problems = data_checks(feed_usable, feed_message, agreement_verdict, combined)
    found = detect(combined, strategies, now)
    new = log.record(found, standings, problems, now) if log is not None else 0
    return Scan(now, problems, found, new)
