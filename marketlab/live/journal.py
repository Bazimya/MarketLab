"""Manual trade recording (stage 8): the trades the owner actually took in MT5, typed in by the owner.

What this file does
-------------------
1. `Journal` keeps two append-only tables in live.sqlite:
     trade_opens   how a trade was opened: when, at what price, how many lots, stop, target, and the saved ticket
                   (stage 7) it followed, if any;
     trade_closes  how it ended: when, at what price, why, and the profit, commission and swap MT5 shows.
   Nothing is ever changed or deleted (database triggers refuse it). A correction is a NEW version of the record
   with a required reason; the latest version counts and every earlier one stays visible.
2. Times are typed as MT5 shows them (the broker's server clock, config/sessions.yaml) and stored in UTC. A time
   that doesn't exist or happens twice at a daylight-saving change is refused rather than guessed.
3. `open_problems()` / `close_problems()` refuse impossible records (a volume the broker can't trade, a stop on the
   wrong side of the entry, a close before the open, a time in the future, a buy recorded against a sell ticket).
4. `review()` compares each trade with its plan, one trade at a time:
     - the fill against the ticket's expected fill, the volume and stop/target against the ticket;
     - whether it was opened inside the 15-minute window the research tested, and closed by the time exit;
     - the risk actually taken (money to the stop, and as % of the ticket's balance);
     - the result: MT5's profit checked against the prices typed (a typo shows up as a difference), the net result
       after commission and swap, and that result in R (multiples of the money at risk).
   Totals across trades are stage 9.

MarketLab places no orders and reads nothing from the broker: everything here is what the owner typed.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

import pandas as pd

from marketlab.instruments.model import InstrumentModel
from marketlab.timeutils import ServerClock, server_to_utc

EXIT_REASONS = ("stop loss", "take profit", "time exit (closed by hand)", "closed early by hand", "other")
ENTRY_WINDOW = pd.Timedelta(minutes=15)
PROFIT_TOLERANCE = 0.02          # USD: MT5's profit may differ from the typed prices by rounding only


class JournalError(ValueError):
    """A record that can't be saved, with every reason."""


def server_time_to_utc(server_time: pd.Timestamp, clock: ServerClock) -> pd.Timestamp:
    """A naive MT5 server time to UTC. Daylight-saving gaps and repeats are refused, never guessed."""
    utc, ambiguous, nonexistent = server_to_utc(pd.Series([pd.Timestamp(server_time)]), clock)
    if bool(ambiguous.iloc[0]):
        raise JournalError(f"{server_time:%d %b %Y %H:%M} happens twice on the server clock (daylight saving ends); "
                           "enter a time outside that hour")
    if bool(nonexistent.iloc[0]):
        raise JournalError(f"{server_time:%d %b %Y %H:%M} does not exist on the server clock (daylight saving "
                           "starts); check the time in MT5")
    return utc.iloc[0]


@dataclass
class OpenRecord:
    direction: str                       # long / short
    opened_at: pd.Timestamp              # UTC
    entry_price: float
    lots: float
    stop: Optional[float]
    target: Optional[float]
    preparation_id: Optional[int] = None
    strategy: Optional[str] = None       # from the ticket, or chosen; None = not from any strategy
    broker_symbol: str = "XAUUSD.m"
    mt5_position: str = ""
    note: str = ""


@dataclass
class CloseRecord:
    closed_at: pd.Timestamp              # UTC
    exit_price: float
    exit_reason: str
    profit: float                        # MT5 "Profit" column, USD
    commission: float = 0.0              # as MT5 shows it (a cost is negative)
    swap: float = 0.0
    note: str = ""


def _on_step(lots: float, instrument: InstrumentModel) -> bool:
    steps = lots / instrument.volume_step
    return abs(steps - round(steps)) < 1e-6


def open_problems(r: OpenRecord, instrument: InstrumentModel, now: pd.Timestamp,
                  ticket: Optional[dict[str, Any]] = None) -> list[str]:
    problems = []
    if r.direction not in ("long", "short"):
        problems.append("Side must be buy or sell.")
    if r.opened_at > now:
        problems.append("The opening time is in the future.")
    if not r.entry_price > 0:
        problems.append("Enter the price the trade opened at.")
    if not instrument.min_lot <= r.lots <= instrument.max_lot or not _on_step(r.lots, instrument):
        problems.append(f"Volume {r.lots:g} is not one the broker trades ({instrument.min_lot:g} to "
                        f"{instrument.max_lot:g} lots, in steps of {instrument.volume_step:g}).")
    long = r.direction == "long"
    if r.stop is not None and r.entry_price > 0 and ((long and r.stop >= r.entry_price)
                                                     or (not long and r.stop <= r.entry_price)):
        problems.append(f"A {'buy' if long else 'sell'} stop must be {'below' if long else 'above'} the entry price.")
    if r.target is not None and r.entry_price > 0 and ((long and r.target <= r.entry_price)
                                                       or (not long and r.target >= r.entry_price)):
        problems.append(f"A {'buy' if long else 'sell'} target must be {'above' if long else 'below'} the entry price.")
    if ticket is not None:
        if ticket["direction"] != r.direction:
            problems.append(f"Ticket {ticket['preparation_id']} is a {'buy' if ticket['direction'] == 'long' else 'sell'}"
                            "; this trade is the other side.")
        if r.opened_at < pd.Timestamp(ticket["saved_at"]) - pd.Timedelta(minutes=5):
            problems.append(f"The trade opened before ticket {ticket['preparation_id']} was saved.")
    return problems


def close_problems(c: CloseRecord, opened_at: pd.Timestamp, now: pd.Timestamp) -> list[str]:
    problems = []
    if c.closed_at < opened_at:
        problems.append("The closing time is before the opening time.")
    if c.closed_at > now:
        problems.append("The closing time is in the future.")
    if not c.exit_price > 0:
        problems.append("Enter the price the trade closed at.")
    if c.exit_reason not in EXIT_REASONS:
        problems.append("Choose why the trade closed.")
    return problems


# --- storage ----------------------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_opens (
    entry_id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL, version INTEGER NOT NULL,
    recorded_at TEXT NOT NULL, preparation_id INTEGER, strategy TEXT, direction TEXT NOT NULL,
    broker_symbol TEXT NOT NULL, opened_at TEXT NOT NULL, entry_price REAL NOT NULL, lots REAL NOT NULL,
    stop REAL, target REAL, mt5_position TEXT NOT NULL, note TEXT NOT NULL, correction_reason TEXT,
    UNIQUE (trade_id, version)
);
CREATE TABLE IF NOT EXISTS trade_closes (
    entry_id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL, version INTEGER NOT NULL,
    recorded_at TEXT NOT NULL, closed_at TEXT NOT NULL, exit_price REAL NOT NULL, exit_reason TEXT NOT NULL,
    profit REAL NOT NULL, commission REAL NOT NULL, swap REAL NOT NULL, note TEXT NOT NULL, correction_reason TEXT,
    UNIQUE (trade_id, version)
);
CREATE TRIGGER IF NOT EXISTS trade_opens_no_update BEFORE UPDATE ON trade_opens
BEGIN SELECT RAISE(ABORT, 'the trade journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trade_opens_no_delete BEFORE DELETE ON trade_opens
BEGIN SELECT RAISE(ABORT, 'the trade journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trade_closes_no_update BEFORE UPDATE ON trade_closes
BEGIN SELECT RAISE(ABORT, 'the trade journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trade_closes_no_delete BEFORE DELETE ON trade_closes
BEGIN SELECT RAISE(ABORT, 'the trade journal is append-only'); END;
"""


def _iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class Journal:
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

    # -- writing ------------------------------------------------------------------------------------------------------

    def _ticket(self, conn: sqlite3.Connection, preparation_id: Optional[int]) -> Optional[dict[str, Any]]:
        if preparation_id is None:
            return None
        try:
            row = conn.execute("SELECT * FROM trade_preparations WHERE preparation_id=?", (preparation_id,)).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is None:
            raise JournalError(f"There is no saved ticket {preparation_id}.")
        return dict(row)

    def record_open(self, r: OpenRecord, instrument: InstrumentModel, now: pd.Timestamp,
                    trade_id: Optional[int] = None, reason: Optional[str] = None) -> int:
        """A new trade, or (with trade_id and a reason) a corrected version of one."""
        with self._connect() as conn:
            ticket = self._ticket(conn, r.preparation_id)
            if ticket is not None:
                r.strategy = ticket["strategy"]
                used = conn.execute(
                    "SELECT o.trade_id FROM trade_opens o WHERE o.preparation_id=? AND o.version = (SELECT MAX(version)"
                    " FROM trade_opens WHERE trade_id=o.trade_id)", (r.preparation_id,)).fetchone()
                if used is not None and used["trade_id"] != trade_id:
                    raise JournalError(f"Ticket {r.preparation_id} is already linked to trade {used['trade_id']}.")
            problems = open_problems(r, instrument, now, ticket)
            version = 1
            if trade_id is not None:
                current = conn.execute("SELECT MAX(version) AS v FROM trade_opens WHERE trade_id=?",
                                       (trade_id,)).fetchone()["v"]
                if current is None:
                    problems.append(f"There is no trade {trade_id} to correct.")
                elif not (reason or "").strip():
                    problems.append("A correction needs a reason.")
                version = (current or 0) + 1
            if problems:
                raise JournalError(" ".join(problems))
            if trade_id is None:
                trade_id = (conn.execute("SELECT MAX(trade_id) AS t FROM trade_opens").fetchone()["t"] or 0) + 1
            conn.execute(
                "INSERT INTO trade_opens (trade_id, version, recorded_at, preparation_id, strategy, direction, "
                "broker_symbol, opened_at, entry_price, lots, stop, target, mt5_position, note, correction_reason) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (trade_id, version, _iso(now), r.preparation_id, r.strategy, r.direction, r.broker_symbol,
                 _iso(r.opened_at), r.entry_price, r.lots, r.stop, r.target, r.mt5_position.strip(), r.note.strip(),
                 (reason or "").strip() or None))
        return trade_id

    def record_close(self, trade_id: int, c: CloseRecord, now: pd.Timestamp, reason: Optional[str] = None) -> int:
        """Close a trade, or (with a reason) correct its close. Returns the version saved."""
        with self._connect() as conn:
            opened = conn.execute("SELECT opened_at FROM trade_opens WHERE trade_id=? ORDER BY version DESC LIMIT 1",
                                  (trade_id,)).fetchone()
            if opened is None:
                raise JournalError(f"There is no trade {trade_id}.")
            problems = close_problems(c, pd.Timestamp(opened["opened_at"]), now)
            current = conn.execute("SELECT MAX(version) AS v FROM trade_closes WHERE trade_id=?",
                                   (trade_id,)).fetchone()["v"]
            if current is not None and not (reason or "").strip():
                problems.append(f"Trade {trade_id} is already closed; changing the close is a correction and needs a "
                                "reason.")
            if problems:
                raise JournalError(" ".join(problems))
            version = (current or 0) + 1
            conn.execute(
                "INSERT INTO trade_closes (trade_id, version, recorded_at, closed_at, exit_price, exit_reason, profit, "
                "commission, swap, note, correction_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (trade_id, version, _iso(now), _iso(c.closed_at), c.exit_price, c.exit_reason, c.profit, c.commission,
                 c.swap, c.note.strip(), (reason or "").strip() or None))
        return version

    # -- reading ------------------------------------------------------------------------------------------------------

    def _frame(self, sql: str, times: tuple[str, ...]) -> pd.DataFrame:
        with self._connect() as conn:
            frame = pd.read_sql_query(sql, conn)
        for col in times:
            frame[col] = pd.to_datetime(frame[col], utc=True)
        return frame

    def history(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Every version of every record, oldest first: nothing is hidden."""
        return (self._frame("SELECT * FROM trade_opens ORDER BY trade_id, version", ("recorded_at", "opened_at")),
                self._frame("SELECT * FROM trade_closes ORDER BY trade_id, version", ("recorded_at", "closed_at")))

    def trades(self) -> pd.DataFrame:
        """One row per trade: its latest open joined to its latest close (if closed)."""
        opens, closes = self.history()
        if opens.empty:
            return opens
        latest_open = opens.sort_values("version").groupby("trade_id").tail(1)
        latest_close = closes.sort_values("version").groupby("trade_id").tail(1)
        keep = ["trade_id", "closed_at", "exit_price", "exit_reason", "profit", "commission", "swap"]
        merged = latest_open.merge(latest_close[keep] if not closes.empty else pd.DataFrame(columns=keep),
                                   on="trade_id", how="left")
        n_open, n_close = opens.groupby("trade_id").size(), closes.groupby("trade_id").size()
        merged["corrections"] = [int(n_open.get(t, 1) - 1 + max(n_close.get(t, 0) - 1, 0)) for t in merged["trade_id"]]
        return merged.sort_values("trade_id", ascending=False).reset_index(drop=True)


# --- plan against reality, one trade at a time ------------------------------------------------------------------------


def _num(v: Any) -> Optional[float]:
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else float(v)


def review(trade: dict[str, Any], instrument: InstrumentModel, ticket: Optional[dict[str, Any]] = None,
           opportunity: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Facts about one trade. Every money figure comes from the typed prices and the configured contract."""
    long = trade["direction"] == "long"
    sign = 1.0 if long else -1.0
    entry, lots = float(trade["entry_price"]), float(trade["lots"])
    stop, target = _num(trade.get("stop")), _num(trade.get("target"))
    out: dict[str, Any] = {"notes": []}
    out["risk_money"] = instrument.price_to_money(abs(entry - stop), lots) if stop is not None else None
    if stop is None:
        out["notes"].append("No stop loss was recorded: the risk on this trade was not limited.")

    if ticket is not None:
        expected = float(ticket["entry_estimate"])
        worse = (entry - expected) * sign                  # positive: paid more for a buy / got less for a sell
        out["fill_vs_ticket"] = worse
        out["fill_vs_ticket_money"] = instrument.price_to_money(worse, lots)
        out["lots_vs_ticket"] = lots - float(ticket["lots"])
        out["risk_percent_of_balance"] = (out["risk_money"] / float(ticket["balance"]) * 100
                                          if out["risk_money"] is not None else None)
        if abs(out["lots_vs_ticket"]) > 1e-9:
            out["notes"].append(f"Volume {lots:.2f} differs from the ticket's {float(ticket['lots']):.2f}.")
        if stop is None or abs(stop - float(ticket["stop"])) > 1e-9:
            out["notes"].append("The stop differs from the ticket's.")
        t_target = _num(ticket.get("target"))
        if (target is None) != (t_target is None) or (target is not None and abs(target - t_target) > 1e-9):
            out["notes"].append("The take profit differs from the ticket's.")
    else:
        out["notes"].append("Not linked to a saved ticket: there is no plan to compare with.")

    if opportunity is not None:
        start = pd.Timestamp(opportunity["entry_time"])
        opened = pd.Timestamp(trade["opened_at"])
        out["opened_in_window"] = start <= opened < start + ENTRY_WINDOW
        if not out["opened_in_window"]:
            out["notes"].append(f"Opened {'before' if opened < start else 'after'} the 15-minute window the research "
                                "tested.")
        exit_at = opportunity.get("exit_at")
        closed_at = trade.get("closed_at")
        if exit_at is not None and not pd.isna(exit_at) and closed_at is not None and not pd.isna(closed_at):
            if pd.Timestamp(closed_at) > pd.Timestamp(exit_at) + ENTRY_WINDOW:
                out["notes"].append("Held past the strategy's time exit.")

    exit_price = _num(trade.get("exit_price"))
    out["closed"] = exit_price is not None
    if exit_price is not None:
        from_prices = instrument.price_to_money((exit_price - entry) * sign, lots)
        profit = float(trade["profit"])
        out["profit_from_prices"] = from_prices
        out["profit_check"] = profit - from_prices
        if abs(out["profit_check"]) > PROFIT_TOLERANCE:
            out["notes"].append(f"MT5's profit ({profit:.2f}) differs from the typed prices ({from_prices:.2f}) by "
                                f"{profit - from_prices:+.2f} USD: check the prices, volume and profit.")
        out["net"] = profit + float(trade.get("commission") or 0) + float(trade.get("swap") or 0)
        out["r_multiple"] = out["net"] / out["risk_money"] if out["risk_money"] else None
    return out


def reviewed(trades: pd.DataFrame, tickets: pd.DataFrame, opportunities: pd.DataFrame,
             instrument: InstrumentModel) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each trade (latest versions) with its review, matched to its ticket and that ticket's opportunity."""
    by_ticket = {int(t["preparation_id"]): t.to_dict() for _, t in tickets.iterrows()} if not tickets.empty else {}
    by_setup = ({(o["strategy"], o["setup_id"]): o.to_dict() for _, o in opportunities.iterrows()}
                if not opportunities.empty else {})
    out = []
    for _, row in trades.iterrows():
        t = row.to_dict()
        ticket = by_ticket.get(int(t["preparation_id"])) if pd.notna(t["preparation_id"]) else None
        opp = by_setup.get((ticket["strategy"], ticket["setup_id"])) if ticket else None
        r = review(t, instrument, ticket, opp)
        r["setup_id"] = ticket["setup_id"] if ticket else None
        out.append((t, r))
    return out
