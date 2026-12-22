"""Contract maths for one instrument: price moves -> money, and lot-size rules.

Every number comes from the configured InstrumentSpec. Nothing is assumed: if a value
needed for a calculation is missing, MissingSpecificationError names it.

The key formula (CLAUDE.md Rule 7, no generic pip-value shortcut):

    money = price_change / tick_size * tick_value * lots

e.g. with tick_size 0.01 and tick_value 1.00 USD, a 1.40 move on 0.71 lots is
    1.40 / 0.01 * 1.00 * 0.71 = 99.40 USD.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from marketlab.config import InstrumentSpec


class MissingSpecificationError(Exception):
    """A calculation needs instrument or cost values that are not configured."""


def require(values: dict[str, object], what: str) -> None:
    missing = [name for name, value in values.items() if value is None]
    if missing:
        raise MissingSpecificationError(
            f"{what} can't be calculated: missing in config/instruments.yaml: {', '.join(missing)}"
        )


@dataclass(frozen=True)
class InstrumentModel:
    symbol: str
    tick_size: float
    tick_value: float
    price_precision: int
    min_lot: float
    max_lot: float
    volume_step: float
    account_currency: str
    verification_status: str

    @classmethod
    def from_spec(cls, spec: InstrumentSpec) -> "InstrumentModel":
        require(
            {
                "tick_size": spec.tick_size,
                "tick_value": spec.tick_value,
                "price_precision": spec.price_precision,
                "min_lot": spec.min_lot,
                "max_lot": spec.max_lot,
                "volume_step": spec.volume_step,
                "broker.account_currency": spec.broker.account_currency,
            },
            f"{spec.symbol} contract maths",
        )
        return cls(
            symbol=spec.symbol,
            tick_size=spec.tick_size,  # type: ignore[arg-type]
            tick_value=spec.tick_value,  # type: ignore[arg-type]
            price_precision=spec.price_precision,  # type: ignore[arg-type]
            min_lot=spec.min_lot,  # type: ignore[arg-type]
            max_lot=spec.max_lot,  # type: ignore[arg-type]
            volume_step=spec.volume_step,  # type: ignore[arg-type]
            account_currency=spec.broker.account_currency,  # type: ignore[arg-type]
            verification_status=spec.verification_status,
        )

    @property
    def point(self) -> float:
        """The smallest quoted price unit (MT5 'point'): 10^-digits, e.g. 0.01 for 2 decimals."""
        return 10.0 ** -self.price_precision

    def price_to_money(self, price_change: float, lots: float) -> float:
        """Money value, in account currency, of a price change on a position of `lots`."""
        return price_change / self.tick_size * self.tick_value * lots

    def round_lots_down(self, lots: float) -> float:
        """Round DOWN to the broker's volume step (rounding up would risk more than allowed)."""
        steps = math.floor(lots / self.volume_step + 1e-9)
        return round(steps * self.volume_step, 10)
