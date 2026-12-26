"""Trade preparation (stage 7): turn a live opportunity into an exact, checked MT5 order ticket. Nothing is sent.

What this file does
-------------------
`prepare()` takes one opportunity (stage 6), the live quote, the account balance the owner types and a risk
percentage, and returns:
  - the lot size, from the existing tested sizer (marketlab/risk/sizing.py) and the configured XAUUSD.m contract:
        lots = (balance x risk %) / (loss per lot at the stop), rounded DOWN to the 0.01 volume step;
  - the expected fill (buy at the ask, sell at the bid, each with the configured slippage against you), and the
    estimated loss at the stop and profit at the target with every configured cost, in USD;
  - the order exactly as it goes into MT5 (symbol, side, volume, stop loss, take profit) and the time to close it;
  - `refusals`: every reason the ticket must not be used. The numbers are still computed where possible so the
    owner can see them, but a ticket with refusals is a preview and can't be saved.

The checks mirror the backtest's own rejections (marketlab/backtest/engine.py), so a ticket that passes is a trade
the research would also have taken:
  - only an opportunity in its ENTRY NOW window, with all live-data checks passing and a fresh quote;
  - the stop and target still on the right side of the price the position closes on (bid for a buy, ask for a
    sell: the same prices MT5 uses to trigger them, and the same the backtest checks);
  - risk above 0 and never above the configured risk per trade (config/research.yaml);
  - a lot size the broker accepts (below the minimum lot is refused, never rounded up).

The research sized each trade from the price at the signal bar's close. Here the size comes from the live price,
so the money at risk stays at the chosen percentage although the price has moved; both prices are shown.

Not checked, because MarketLab does not have the numbers: margin and the broker's minimum stop distance. MT5 shows
both in its order window.

`PreparationLog` keeps each ticket the owner approves (append-only; the approval itself is in
marketlab/live/approvals.py), for stage 8 to link the real trade to. `Ticket.invalidated_if()` lists what cancels the
setup before it is entered. The account-wide limits (open trades, open risk, daily loss) are checked separately, in
marketlab/risk/limits.py.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

import pandas as pd

from marketlab.instruments.costs import CostModel
from marketlab.instruments.model import InstrumentModel
from marketlab.live import opportunities as op
from marketlab.risk.sizing import size_position

LONDON = "Europe/London"


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    time: pd.Timestamp


@dataclass
class Ticket:
    strategy: str
    version: str
    setup_id: str
    direction: str
    broker_symbol: str
    balance: float
    risk_percent: float
    quote: Quote
    signal_close: float
    entry_estimate: Optional[float]          # expected fill price, slippage included
    stop: float
    target: Optional[float]
    exit_at: Optional[pd.Timestamp]
    lots: float
    risk_budget: float                       # balance x risk %
    loss_at_stop: Optional[float]            # estimated, all configured costs included
    profit_at_target: Optional[float]
    reward_risk: Optional[float]             # from the expected fill, costs included
    capped_at_max_lot: bool
    cost_notes: list[str]
    refusals: list[str] = field(default_factory=list)
    entry_until: Optional[pd.Timestamp] = None   # end of the 15-minute window the research tested

    @property
    def usable(self) -> bool:
        return not self.refusals

    @property
    def side(self) -> str:
        return "BUY" if self.direction == "long" else "SELL"

    def invalidated_if(self) -> list[str]:
        """The conditions that cancel this setup before it is entered: if any holds, don't place the order."""
        closes_on = "bid" if self.direction == "long" else "ask"
        out = []
        if self.entry_until is not None:
            out.append(f"It is {self.entry_until.tz_convert(LONDON):%H:%M} London ({self.entry_until:%H:%M} UTC) or "
                       "later: the entry window the research tested has closed.")
        out.append(f"The {closes_on} reaches the stop ({self.stop:.2f}) before you enter.")
        if self.target is not None:
            out.append(f"The {closes_on} reaches the take profit ({self.target:.2f}) before you enter: the move "
                       "has happened without you.")
        out.append("The live-data checks on this page fail or the MT5 feed stops.")
        out.append("MT5's order window shows a different volume, stop or take profit than this ticket.")
        return out

    def mt5_steps(self) -> list[str]:
        """The order, step by step, as it is entered in MT5's New Order window."""
        exit_text = (f"{self.exit_at.tz_convert(LONDON):%H:%M} London ({self.exit_at:%H:%M} UTC)"
                     if self.exit_at is not None else "no time exit")
        return [
            f"In MT5 press New Order and choose the symbol {self.broker_symbol}.",
            "Type: Market Execution.",
            f"Volume: {self.lots:.2f}",
            f"Stop Loss: {self.stop:.2f}",
            f"Take Profit: {self.target:.2f}" if self.target is not None else "Take Profit: leave empty (0.00)",
            f"Press {'Buy by Market' if self.direction == 'long' else 'Sell by Market'}.",
            f"Close the trade yourself at {exit_text} if it is still open: that is the strategy's time exit.",
        ]


def _cost_notes(costs: CostModel) -> list[str]:
    d = costs.describe()
    return [
        f"Spread: the live bid/ask is used for the entry; the backtest assumed {d['spread']['fixed_points']} points "
        f"({d['spread']['source_category']}).",
        f"Slippage: {d['slippage']['points_per_market_fill']} points against you per market or stop fill "
        f"({d['slippage']['source_category']}); none on a take-profit.",
        f"Commission: {d['commission']['type']} ({d['commission']['source_category']}). Swap: none on this "
        "swap-free account.",
    ]


def prepare(o: op.Opportunity, now: pd.Timestamp, data_problems: list[str], feed_usable: bool,
            quote: Optional[Quote], balance: float, risk_percent: float, max_risk_percent: float,
            instrument: InstrumentModel, costs: CostModel, broker_symbol: str = "XAUUSD.m") -> Ticket:
    long = o.direction == "long"
    refusals: list[str] = []
    state = o.state(now)
    if state != op.ENTRY_NOW:
        refusals.append(f"This opportunity is {state}: only the 15 minutes after the signal bar closes match what "
                        "was tested.")
    refusals += [f"Live data: {p}" for p in data_problems]
    if not feed_usable or quote is None:
        refusals.append("No fresh live price: the ticket needs the current bid and ask from MT5.")
    if not 0 < risk_percent <= max_risk_percent:
        refusals.append(f"Risk must be above 0% and at most {max_risk_percent:g}% (the configured risk per trade).")
    if balance <= 0:
        refusals.append("Enter your account balance (above 0).")

    slip = costs.slippage_price()
    entry = None
    stop_passed = False
    if quote is not None:
        entry = quote.ask + slip if long else quote.bid - slip
        closes_on = quote.bid if long else quote.ask          # the price MT5 checks the stop and target against
        if (long and closes_on <= o.stop) or (not long and closes_on >= o.stop):
            stop_passed = True                 # no meaningful size: the stop is behind the price
            refusals.append(f"The price ({closes_on:.2f}) has already reached the stop ({o.stop:.2f}).")
        if o.target is not None and ((long and closes_on >= o.target) or (not long and closes_on <= o.target)):
            refusals.append(f"The price ({closes_on:.2f}) has already reached the target ({o.target:.2f}).")

    sizing_entry = entry if entry is not None else o.signal_close
    sized = size_position(max(balance, 0.0), max(risk_percent, 0.0), sizing_entry, o.stop, instrument)
    if balance > 0 and 0 < risk_percent and not sized.accepted and not stop_passed:
        refusals.append(f"Position size: {sized.rejected_reason}.")
    lots = sized.lots if sized.accepted and not stop_passed else 0.0

    loss = profit = rr = None
    if entry is not None and lots > 0:
        commission = costs.commission_money(lots)
        loss = instrument.price_to_money(abs(entry - o.stop) + slip, lots) + commission
        if o.target is not None:
            profit = instrument.price_to_money(abs(o.target - entry), lots) - commission
            rr = profit / loss if loss > 0 else None

    return Ticket(strategy=o.strategy, version=o.version, setup_id=o.setup_id, direction=o.direction,
                  broker_symbol=broker_symbol, balance=balance, risk_percent=risk_percent,
                  quote=quote if quote is not None else Quote(float("nan"), float("nan"), now),
                  signal_close=o.signal_close, entry_estimate=entry, stop=o.stop, target=o.target, exit_at=o.exit_at,
                  lots=lots, risk_budget=max(balance, 0.0) * max(risk_percent, 0.0) / 100.0, loss_at_stop=loss,
                  profit_at_target=profit, reward_risk=rr, capped_at_max_lot=sized.capped_at_max_lot,
                  cost_notes=_cost_notes(costs), refusals=refusals, entry_until=o.entry_time + op.BAR)


# --- saved tickets ----------------------------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_preparations (
    preparation_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    saved_at         TEXT NOT NULL,
    strategy         TEXT NOT NULL,
    version          TEXT NOT NULL,
    setup_id         TEXT NOT NULL,
    direction        TEXT NOT NULL,
    broker_symbol    TEXT NOT NULL,
    balance          REAL NOT NULL,
    risk_percent     REAL NOT NULL,
    bid              REAL NOT NULL,
    ask              REAL NOT NULL,
    quote_time       TEXT NOT NULL,
    signal_close     REAL NOT NULL,
    entry_estimate   REAL NOT NULL,
    stop             REAL NOT NULL,
    target           REAL,
    exit_at          TEXT,
    lots             REAL NOT NULL,
    risk_budget      REAL NOT NULL,
    loss_at_stop     REAL NOT NULL,
    profit_at_target REAL
);
CREATE TRIGGER IF NOT EXISTS trade_preparations_no_update BEFORE UPDATE ON trade_preparations
BEGIN SELECT RAISE(ABORT, 'trade preparations are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trade_preparations_no_delete BEFORE DELETE ON trade_preparations
BEGIN SELECT RAISE(ABORT, 'trade preparations are append-only'); END;
"""


class TicketRefused(ValueError):
    """A ticket with refusals is a preview and is never saved."""


def _iso(t: Optional[pd.Timestamp]) -> Optional[str]:
    return None if t is None else pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


class PreparationLog:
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

    def save(self, t: Ticket, now: pd.Timestamp) -> int:
        with self._connect() as conn:
            return self.insert(conn, t, now)

    @staticmethod
    def insert(conn: sqlite3.Connection, t: Ticket, now: pd.Timestamp) -> int:
        """Insert inside the caller's transaction (the approval saves the ticket and its decision together)."""
        if not t.usable:
            raise TicketRefused("; ".join(t.refusals))
        cur = conn.execute(
            "INSERT INTO trade_preparations (saved_at, strategy, version, setup_id, direction, broker_symbol, "
            "balance, risk_percent, bid, ask, quote_time, signal_close, entry_estimate, stop, target, exit_at, "
            "lots, risk_budget, loss_at_stop, profit_at_target) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_iso(now), t.strategy, t.version, t.setup_id, t.direction, t.broker_symbol, t.balance,
             t.risk_percent, t.quote.bid, t.quote.ask, _iso(t.quote.time), t.signal_close, t.entry_estimate,
             t.stop, t.target, _iso(t.exit_at), t.lots, t.risk_budget, t.loss_at_stop, t.profit_at_target))
        return int(cur.lastrowid)

    def entries(self) -> pd.DataFrame:
        with self._connect() as conn:
            frame = pd.read_sql_query("SELECT * FROM trade_preparations ORDER BY preparation_id DESC", conn)
        for col in ("saved_at", "quote_time", "exit_at"):
            frame[col] = pd.to_datetime(frame[col], utc=True)
        return frame

    def last_balance(self) -> Optional[float]:
        with self._connect() as conn:
            row = conn.execute("SELECT balance FROM trade_preparations ORDER BY preparation_id DESC LIMIT 1").fetchone()
        return float(row["balance"]) if row else None


def ticket_summary(t: Ticket) -> dict[str, Any]:
    out = asdict(t)
    out["quote"] = asdict(t.quote)
    out["mt5_steps"] = t.mt5_steps()
    return out
