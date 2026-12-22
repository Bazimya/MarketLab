"""Position sizing: how many lots, so that hitting the stop loses about the configured risk.

    risk money     = balance * risk_percent / 100
    loss per lot   = |entry - stop| / tick_size * tick_value
    lots           = risk money / loss per lot, rounded DOWN to the volume step

Rules:
- never round up, because that would risk more than allowed;
- if the result is below the broker's minimum lot, REJECT the trade (taking the minimum
  lot would exceed the risk limit);
- if it is above the maximum lot, use the maximum and record that it was capped;
- costs (spread already in the entry price, commission, slippage beyond the entry) are
  not included in the stop distance, so the actual loss at the stop can be slightly
  larger. Reports show the actual results.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from marketlab.instruments.model import InstrumentModel


@dataclass(frozen=True)
class SizingResult:
    lots: float
    risk_money_budget: float
    risk_money_at_stop: float
    capped_at_max_lot: bool
    rejected_reason: Optional[str] = None

    @property
    def accepted(self) -> bool:
        return self.rejected_reason is None


def size_position(
    balance: float, risk_percent: float, entry_price: float, stop_price: float, instrument: InstrumentModel
) -> SizingResult:
    budget = balance * risk_percent / 100.0
    distance = abs(entry_price - stop_price)
    if balance <= 0:
        return SizingResult(0.0, budget, 0.0, False, "account balance is not positive")
    if distance == 0:
        return SizingResult(0.0, budget, 0.0, False, "stop equals entry price")
    loss_per_lot = instrument.price_to_money(distance, 1.0)
    lots = instrument.round_lots_down(budget / loss_per_lot)
    capped = False
    if lots > instrument.max_lot:
        lots, capped = instrument.max_lot, True
    if lots < instrument.min_lot:
        return SizingResult(0.0, budget, 0.0, False,
                            f"risk budget {budget:.2f} is too small for the minimum lot {instrument.min_lot}")
    return SizingResult(lots, budget, loss_per_lot * lots, capped)
