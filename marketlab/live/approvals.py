"""The owner's decision on each opportunity (Priority 4): approve or reject, kept permanently. Nothing is sent.

What this file does
-------------------
1. `account_check()` gathers what the account limits need from the trade journal (stage 8) and passes it to the
   tested limit check (marketlab/risk/limits.py):
     - open trades: journal trades with no close. The risk of each is the money lost if its stop is hit from its
       recorded entry, with the configured slippage and commission, the same way the ticket estimates its own
       (marketlab/live/preparation.py). A stop already moved past the entry counts as no risk, never as negative;
     - today's closed trades: net results (profit + commission + swap, as typed from MT5) of trades closed on the
       broker's current day (its server clock, config/sessions.yaml), because that is the day MT5 shows.
   The journal only knows what the owner typed; a trade opened in MT5 and not recorded is invisible here.
2. `DecisionLog` keeps one decision per opportunity in an append-only table (database triggers refuse changes):
     approved  the ticket passed every check and every account limit, and the owner said they will place it in MT5
               themselves. The ticket and the decision are saved in one database transaction;
     rejected  the owner decided not to take it, with a reason. A ticket isn't needed, so an opportunity whose
               ticket was refused can still be rejected, and the reason recorded.
   The first decision is final: changing one's mind after seeing the price move would make the record of
   decisions a record of hindsight.
3. `decision_summary()` counts decisions for the outcomes page: approved, rejected by reason, undecided, and
   whether approved tickets were recorded as trades. No profit or result appears (the results stay sealed,
   marketlab/live/outcomes.py).

Approving places no order, opens no connection and reads nothing from the broker: this module imports no network
code (a test checks it), and the owner enters the trade in MT5 by hand or not at all (PRODUCT_VISION.md section 9).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator, Optional

import pandas as pd

from marketlab.instruments.costs import CostModel
from marketlab.instruments.model import InstrumentModel
from marketlab.live import opportunities as op
from marketlab.live.preparation import PreparationLog, Ticket
from marketlab.risk.limits import AccountCheck, Limits, OpenPosition, check_account
from marketlab.timeutils import ServerClock, utc_to_server

APPROVED = "approved"
REJECTED = "rejected"
REJECT_REASONS = ("I don't trust this setup", "News or market conditions", "Account limits or risk",
                  "Not available in time", "Other")


class DecisionRefused(ValueError):
    """The decision can't be recorded; the message says why."""


# --- the account, from the journal ------------------------------------------------------------------------------------


def _missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT


def position_value(price: float, lots: float, instrument: InstrumentModel) -> float:
    """What a position is worth: the money value of the whole price, from the configured contract (for XAUUSD.m,
    a 0.01 step is worth 1.00 USD per lot, so 2,100.00 x 0.20 lots = 42,000 USD = price x 100 oz x lots)."""
    return instrument.price_to_money(price, lots)


def open_positions(trades: pd.DataFrame, instrument: InstrumentModel, costs: CostModel) -> list[OpenPosition]:
    """Journal trades without a close, each with the money lost if its stop is hit (None when it has no stop)."""
    out: list[OpenPosition] = []
    if trades.empty:
        return out
    slip = costs.slippage_price()
    for _, t in trades.iterrows():
        if not _missing(t.get("closed_at")):
            continue
        if _missing(t.get("stop")):
            out.append(OpenPosition(int(t["trade_id"]), None,
                                    position_value(float(t["entry_price"]), float(t["lots"]), instrument)))
            continue
        sign = 1.0 if t["direction"] == "long" else -1.0
        lots = float(t["lots"])
        distance = max((float(t["entry_price"]) - float(t["stop"])) * sign, 0.0)
        risk = instrument.price_to_money(distance + slip, lots) + costs.commission_money(lots)
        out.append(OpenPosition(int(t["trade_id"]), risk, position_value(float(t["entry_price"]), lots, instrument)))
    return out


def server_day(moment: pd.Timestamp, clock: ServerClock):
    return utc_to_server(pd.Series([pd.Timestamp(moment)]), clock).iloc[0].date()


def realised_on(trades: pd.DataFrame, day, clock: ServerClock) -> float:
    """Net result of the trades closed on `day` of the broker's server clock (signed, account currency)."""
    if trades.empty or "closed_at" not in trades:
        return 0.0
    closed = trades[trades["closed_at"].notna()]
    if closed.empty:
        return 0.0
    days = utc_to_server(pd.to_datetime(closed["closed_at"], utc=True), clock).dt.date
    today = closed[days == day]
    return float((today["profit"] + today["commission"].fillna(0) + today["swap"].fillna(0)).sum())


def account_check(trades: pd.DataFrame, now: pd.Timestamp, clock: ServerClock, balance: float, new_risk: float,
                  limits: Limits, instrument: InstrumentModel, costs: CostModel,
                  new_value: float = 0.0) -> AccountCheck:
    return check_account(balance, open_positions(trades, instrument, costs),
                         realised_on(trades, server_day(now, clock), clock), new_risk, limits, new_value)


# --- the decisions ----------------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_decisions (
    decision_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    decided_at      TEXT NOT NULL,
    strategy        TEXT NOT NULL,
    version         TEXT NOT NULL,
    setup_id        TEXT NOT NULL,
    direction       TEXT NOT NULL,
    decision        TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    reason          TEXT,
    note            TEXT NOT NULL,
    preparation_id  INTEGER,
    account         TEXT NOT NULL,
    UNIQUE (strategy, setup_id)
);
CREATE TRIGGER IF NOT EXISTS trade_decisions_no_update BEFORE UPDATE ON trade_decisions
BEGIN SELECT RAISE(ABORT, 'trade decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trade_decisions_no_delete BEFORE DELETE ON trade_decisions
BEGIN SELECT RAISE(ABORT, 'trade decisions are append-only'); END;
"""


def _iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class DecisionLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        PreparationLog(self.path)                     # the tickets table, which approvals write to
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

    def _existing(self, conn: sqlite3.Connection, strategy: str, setup_id: str) -> None:
        row = conn.execute("SELECT decision, decided_at FROM trade_decisions WHERE strategy=? AND setup_id=?",
                           (strategy, setup_id)).fetchone()
        if row is not None:
            raise DecisionRefused(f"This opportunity was already {row['decision']} at {row['decided_at']}; the first "
                                  "decision is final.")

    def approve(self, t: Ticket, account: AccountCheck, now: pd.Timestamp, note: str = "") -> tuple[int, int]:
        """Save the ticket and the approval together. Returns (decision_id, preparation_id)."""
        problems = list(t.refusals) + list(account.refusals)
        if abs(account.new_risk - (t.loss_at_stop or 0.0)) > 1e-6:
            problems.append("The account check was made for a different trade size; check again.")
        if problems:
            raise DecisionRefused(" ".join(problems))
        with self._connect() as conn:
            self._existing(conn, t.strategy, t.setup_id)
            pid = PreparationLog.insert(conn, t, now)
            cur = conn.execute(
                "INSERT INTO trade_decisions (decided_at, strategy, version, setup_id, direction, decision, reason, "
                "note, preparation_id, account) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (_iso(now), t.strategy, t.version, t.setup_id, t.direction, APPROVED, None, note.strip(), pid,
                 json.dumps(asdict(account), sort_keys=True)))
            return int(cur.lastrowid), pid

    def reject(self, o: op.Opportunity, reason: str, note: str, now: pd.Timestamp,
               account: Optional[AccountCheck] = None) -> int:
        if reason not in REJECT_REASONS:
            raise DecisionRefused(f"Choose a reason: {', '.join(REJECT_REASONS)}.")
        if reason == "Other" and not note.strip():
            raise DecisionRefused("With 'Other', write the reason in the note.")
        with self._connect() as conn:
            self._existing(conn, o.strategy, o.setup_id)
            cur = conn.execute(
                "INSERT INTO trade_decisions (decided_at, strategy, version, setup_id, direction, decision, reason, "
                "note, preparation_id, account) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (_iso(now), o.strategy, o.version, o.setup_id, o.direction, REJECTED, reason, note.strip(), None,
                 json.dumps(asdict(account), sort_keys=True) if account is not None else "{}"))
            return int(cur.lastrowid)

    def entries(self) -> pd.DataFrame:
        with self._connect() as conn:
            frame = pd.read_sql_query("SELECT * FROM trade_decisions ORDER BY decision_id DESC", conn)
        frame["decided_at"] = pd.to_datetime(frame["decided_at"], utc=True)
        return frame

    def decision_for(self, strategy: str, setup_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trade_decisions WHERE strategy=? AND setup_id=?",
                               (strategy, setup_id)).fetchone()
        return dict(row) if row is not None else None


# --- totals for the outcomes page -------------------------------------------------------------------------------------


def decision_summary(decisions: pd.DataFrame, opportunities: pd.DataFrame, trades: pd.DataFrame) -> dict[str, Any]:
    """Counts only: what was decided, why, and whether approved tickets became recorded trades."""
    usable = (opportunities[opportunities["checks_passed"] == 1] if not opportunities.empty
              else pd.DataFrame(columns=["strategy", "setup_id"]))
    decided = set(zip(decisions["strategy"], decisions["setup_id"])) if not decisions.empty else set()
    approved = decisions[decisions["decision"] == APPROVED] if not decisions.empty else decisions
    rejected = decisions[decisions["decision"] == REJECTED] if not decisions.empty else decisions
    linked = set(trades["preparation_id"].dropna().astype(int)) if not trades.empty else set()
    approved_ids = set(approved["preparation_id"].dropna().astype(int)) if not approved.empty else set()
    without = 0
    if not trades.empty:
        without = int(sum(1 for p in trades["preparation_id"] if pd.isna(p) or int(p) not in approved_ids))
    return {
        "opportunities": len(usable),
        "approved": len(approved),
        "rejected": len(rejected),
        "undecided": int(sum(1 for k in zip(usable["strategy"], usable["setup_id"]) if k not in decided)),
        "rejected_by_reason": (rejected["reason"].value_counts().to_dict() if not rejected.empty else {}),
        "approved_recorded": len(approved_ids & linked),
        "approved_not_recorded": len(approved_ids - linked),
        "trades_without_approval": without,
    }
