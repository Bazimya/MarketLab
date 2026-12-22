"""The trade proposal: what a strategy hands to the risk and backtest modules.

This lives in its own small module so that strategies, risk and backtest can all use
it without importing each other (CLAUDE.md §9: risk must not import strategies).

Timing convention (CLAUDE.md Rule 4, no look-ahead):
- every bar is stamped with its OPEN time, as MT5 does;
- a proposal's `signal_time` is the open time of the bar whose *completed* data
  produced the signal, so the signal is known only when that bar closes;
- the backtest therefore enters at the open of the NEXT bar, never earlier.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

import pandas as pd

Direction = Literal["long", "short"]


@dataclass(frozen=True)
class TradeProposal:
    signal_time: pd.Timestamp          # open time (UTC) of the completed signal bar
    direction: Direction
    stop_price: float                  # required: no trade without a defined stop
    take_profit_price: Optional[float] = None
    setup_id: str = ""
    explanation: str = ""
    extra: dict = field(default_factory=dict, compare=False)
    # Optional time exit (UTC): a position still open is closed at the OPEN of the first bar
    # starting at or after this moment, as a market order with full costs.
    exit_at: Optional[pd.Timestamp] = None

    def __post_init__(self) -> None:
        if self.direction not in ("long", "short"):
            raise ValueError(f"direction must be 'long' or 'short', got '{self.direction}'")
        if self.signal_time.tzinfo is None:
            raise ValueError("signal_time must be timezone-aware UTC")
        if self.exit_at is not None:
            if self.exit_at.tzinfo is None:
                raise ValueError("exit_at must be timezone-aware UTC")
            if self.exit_at <= self.signal_time:
                raise ValueError("exit_at must be after signal_time")
