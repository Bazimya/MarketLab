"""The trade simulator: turns trade proposals into simulated trades on historical bars.

Execution model (every rule here is reported as an assumption)
---------------------------------------------------------------
Prices: bar OHLC prices are treated as BID prices (MT5 bar exports are generally
bid-based; unverified for the owner's broker). The ask is bid + spread for that bar.
    long : buy at the ask, sell at the bid;  stop/target checked against the BID
    short: sell at the bid, buy at the ask;  stop/target checked against the ASK (bid + spread)

Timing (no look-ahead): a proposal for signal bar t is filled at the OPEN of the first
bar that starts at or after t + one timeframe. Its size is computed from the signal
bar's close, the last price known at decision time.

Fills:
- entry: market order at the open, plus adverse slippage;
- stop: filled at the stop minus slippage. If a later bar OPENS beyond the stop (a gap),
  the fill is that open price minus slippage, which is worse than the stop;
- take-profit: a limit order filled exactly at the target, with no slippage. If a bar
  opens beyond the target, the fill is still the target: a favourable gap is never
  credited (conservative);
- both stop and target inside one bar: the stop is assumed to come first and the trade
  is marked AMBIGUOUS (CLAUDE.md Rule 5);
- time exit (only if the proposal sets `exit_at`): closed at the OPEN of the first bar
  starting at or after `exit_at`, as a market order with slippage, marked `time_exit`.
  Gaps through the stop or target at that same open are handled first, as above;
- end of data with the position still open: closed at the last bar's close (market fill,
  with slippage), and marked `end_of_data`.

Rejections (recorded, never silent): signal time not on a bar; stop or target on the wrong
side; stop or target already passed at the entry open; position already open (one
position at a time); entry outside the allowed sessions; size below the minimum lot; entry
bar at or after the proposal's time exit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd

from marketlab.analysis.sessions import session_names
from marketlab.config import SessionsConfig
from marketlab.data.formats import timeframe_delta
from marketlab.instruments.costs import CostModel
from marketlab.instruments.model import InstrumentModel
from marketlab.risk.sizing import size_position
from marketlab.signals import TradeProposal


class BacktestDataError(Exception):
    """The bar data handed to the backtest is unusable (unsorted, duplicated, invalid)."""


@dataclass(frozen=True)
class BacktestSettings:
    timeframe: str
    starting_balance: float
    risk_per_trade_percent: float
    allowed_sessions: tuple[str, ...] = ()  # empty = no session restriction


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    rejected: list[dict[str, Any]]
    equity: pd.DataFrame
    settings: BacktestSettings
    costs: dict[str, Any]
    bars_first: Optional[pd.Timestamp]
    bars_last: Optional[pd.Timestamp]
    bar_count: int
    proposals_received: int = 0
    notes: list[str] = field(default_factory=list)


def check_bars(bars: pd.DataFrame) -> None:
    required = ["time_utc", "open", "high", "low", "close", "spread"]
    missing = [c for c in required if c not in bars]
    if missing:
        raise BacktestDataError(f"bars are missing columns {missing}")
    t = bars["time_utc"]
    if t.isna().any():
        raise BacktestDataError("bars contain rows without a UTC time")
    if str(t.dt.tz) != "UTC":
        raise BacktestDataError("bar times must be UTC")
    if not t.is_monotonic_increasing or t.duplicated().any():
        raise BacktestDataError("bar times must be strictly increasing (no duplicates, sorted)")
    prices = bars[["open", "high", "low", "close"]]
    if prices.isna().any().any() or (prices <= 0).any().any():
        raise BacktestDataError("bars contain missing or non-positive prices")
    o, h, l, c = (bars[x] for x in ("open", "high", "low", "close"))
    if ((h < l) | (h < np.maximum(o, c)) | (l > np.minimum(o, c))).any():
        raise BacktestDataError("bars contain impossible OHLC values")


def _simulate_exit(
    p: TradeProposal, o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray,
    spreads: np.ndarray, entry_idx: int, slip: float, time_exit_idx: Optional[int] = None,
) -> dict[str, Any]:
    """Walk forward from the entry bar until the stop, the target, the time exit or the end of data."""
    stop, target = p.stop_price, p.take_profit_price
    long = p.direction == "long"
    for i in range(entry_idx, len(o)):
        s = spreads[i]
        # Prices the exit is checked against: bid for longs, ask (bid + spread) for shorts.
        op, hi, lo = (o[i], h[i], l[i]) if long else (o[i] + s, h[i] + s, l[i] + s)
        if i > entry_idx:  # gap at the open of a later bar
            if (long and op <= stop) or (not long and op >= stop):
                fill = op - slip if long else op + slip
                return dict(exit_idx=i, exit_fill=fill, reason="stop", gap=True, ambiguous=False, exit_spread=s, exit_slip=slip)
            if target is not None and ((long and op >= target) or (not long and op <= target)):
                return dict(exit_idx=i, exit_fill=target, reason="take_profit", gap=True, ambiguous=False, exit_spread=s, exit_slip=0.0)
            if i == time_exit_idx:  # market exit at this bar's open
                fill = op - slip if long else op + slip
                return dict(exit_idx=i, exit_fill=fill, reason="time_exit", gap=False, ambiguous=False, exit_spread=s, exit_slip=slip)
        hit_stop = lo <= stop if long else hi >= stop
        hit_target = target is not None and (hi >= target if long else lo <= target)
        if hit_stop:
            fill = stop - slip if long else stop + slip
            return dict(exit_idx=i, exit_fill=fill, reason="stop", gap=False, ambiguous=bool(hit_target), exit_spread=s, exit_slip=slip)
        if hit_target:
            return dict(exit_idx=i, exit_fill=target, reason="take_profit", gap=False, ambiguous=False, exit_spread=s, exit_slip=0.0)
    last = len(o) - 1
    s = spreads[last]
    fill = c[last] - slip if long else c[last] + s + slip
    return dict(exit_idx=last, exit_fill=fill, reason="end_of_data", gap=False, ambiguous=False, exit_spread=s, exit_slip=slip)


def run_backtest(
    bars: pd.DataFrame,
    proposals: Sequence[TradeProposal],
    instrument: InstrumentModel,
    costs: CostModel,
    settings: BacktestSettings,
    sessions: Optional[SessionsConfig] = None,
) -> BacktestResult:
    check_bars(bars)
    bars = bars.reset_index(drop=True)
    step = timeframe_delta(settings.timeframe)
    times = bars["time_utc"]
    o, h, l, c = (bars[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    spreads = np.array([costs.spread_price(v) for v in bars["spread"].to_numpy(float)])
    slip = costs.slippage_price()
    time_index = {t: i for i, t in enumerate(times)}

    balance = settings.starting_balance
    busy_until_idx = -1
    trades: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    equity = [{"time_utc": times.iloc[0] if len(times) else None, "balance": balance, "event": "start"}]

    def reject(p: TradeProposal, reason: str) -> None:
        rejected.append({"signal_time": p.signal_time, "direction": p.direction, "setup_id": p.setup_id, "reason": reason})

    for p in sorted(proposals, key=lambda x: x.signal_time):
        signal_idx = time_index.get(p.signal_time)
        if signal_idx is None:
            reject(p, "signal_time is not the open time of a bar in the data")
            continue
        entry_idx = int(times.searchsorted(p.signal_time + step, side="left"))
        if entry_idx >= len(bars):
            reject(p, "no bar after the signal bar to enter on")
            continue
        if entry_idx <= busy_until_idx:
            reject(p, "a position is already open (one position at a time)")
            continue
        entry_time = times.iloc[entry_idx]
        if settings.allowed_sessions and sessions is not None:
            if not set(session_names(entry_time, sessions)) & set(settings.allowed_sessions):
                reject(p, f"entry time outside allowed sessions {list(settings.allowed_sessions)}")
                continue

        long = p.direction == "long"
        # Sizing uses only what was known at the signal bar's close.
        ref = c[signal_idx] + spreads[signal_idx] if long else c[signal_idx]
        if (long and p.stop_price >= ref) or (not long and p.stop_price <= ref):
            reject(p, "stop is on the wrong side of the price at signal time")
            continue
        if p.take_profit_price is not None and ((long and p.take_profit_price <= ref) or (not long and p.take_profit_price >= ref)):
            reject(p, "take-profit is on the wrong side of the price at signal time")
            continue

        s0 = spreads[entry_idx]
        entry_fill = o[entry_idx] + s0 + slip if long else o[entry_idx] - slip
        check_price = o[entry_idx] if long else o[entry_idx] + s0  # bid for longs, ask for shorts
        if (long and check_price <= p.stop_price) or (not long and check_price >= p.stop_price):
            reject(p, "stop already passed at the entry bar's open (gap)")
            continue
        if p.take_profit_price is not None and (
            (long and check_price >= p.take_profit_price) or (not long and check_price <= p.take_profit_price)
        ):
            reject(p, "take-profit already passed at the entry bar's open (gap)")
            continue

        time_exit_idx: Optional[int] = None
        if p.exit_at is not None:
            time_exit_idx = int(times.searchsorted(p.exit_at, side="left"))
            if time_exit_idx <= entry_idx:
                reject(p, "entry bar is at or after the proposal's time exit")
                continue
            if time_exit_idx >= len(bars):
                time_exit_idx = None  # exit time beyond the data: the end-of-data rule applies

        sizing = size_position(balance, settings.risk_per_trade_percent, ref, p.stop_price, instrument)
        if not sizing.accepted:
            reject(p, f"sizing: {sizing.rejected_reason}")
            continue
        lots = sizing.lots

        ex = _simulate_exit(p, o, h, l, c, spreads, entry_idx, slip, time_exit_idx)
        exit_idx = ex["exit_idx"]
        exit_time = times.iloc[exit_idx]
        direction = 1 if long else -1

        net_price = (ex["exit_fill"] - entry_fill) * direction
        spread_price = s0 if long else ex["exit_spread"]
        slippage_price = slip + ex["exit_slip"]
        gross_price = net_price + spread_price + slippage_price

        gross_money = instrument.price_to_money(gross_price, lots)
        spread_money = instrument.price_to_money(spread_price, lots)
        slippage_money = instrument.price_to_money(slippage_price, lots)
        commission = costs.commission_money(lots)
        swap, swap_days = costs.swap_money(p.direction, lots, entry_time, exit_time)
        net_money = gross_money - spread_money - slippage_money - commission + swap

        planned_risk = instrument.price_to_money(abs(ref - p.stop_price), lots)
        planned_rr = (abs(p.take_profit_price - ref) / abs(ref - p.stop_price)) if p.take_profit_price is not None else None
        balance_before = balance
        balance += net_money
        busy_until_idx = exit_idx

        trades.append(
            {
                "setup_id": p.setup_id,
                "direction": p.direction,
                "signal_time": p.signal_time,
                "entry_time": entry_time,
                "entry_fill": entry_fill,
                "stop_price": p.stop_price,
                "take_profit_price": p.take_profit_price,
                "lots": lots,
                "capped_at_max_lot": sizing.capped_at_max_lot,
                "exit_time": exit_time,
                "exit_fill": ex["exit_fill"],
                "exit_reason": ex["reason"],
                "gap_fill": ex["gap"],
                "ambiguous": ex["ambiguous"],
                "gross_pnl": gross_money,
                "spread_cost": spread_money,
                "slippage_cost": slippage_money,
                "commission": commission,
                "swap": swap,
                "swap_days": swap_days,
                "net_pnl": net_money,
                "planned_risk": planned_risk,
                "r_multiple": net_money / planned_risk if planned_risk else None,
                "planned_rr": planned_rr,
                "holding": exit_time - entry_time,
                "balance_before": balance_before,
                "balance_after": balance,
                "explanation": p.explanation,
            }
        )
        equity.append({"time_utc": exit_time, "balance": balance, "event": f"trade {len(trades)}"})

    return BacktestResult(
        trades=pd.DataFrame(trades),
        rejected=rejected,
        equity=pd.DataFrame(equity),
        settings=settings,
        costs=costs.describe(),
        bars_first=times.iloc[0] if len(times) else None,
        bars_last=times.iloc[-1] if len(times) else None,
        bar_count=len(bars),
        proposals_received=len(proposals),
    )
