"""Trading costs: spread, slippage, commission and swap (CLAUDE.md Rule 6, §11).

What this file does
-------------------
`CostModel` turns the cost settings in config/instruments.yaml into numbers for the
backtest. It is independent of any strategy.

- Unknown costs are never treated as zero. If any cost setting is missing, building a
  CostModel raises MissingSpecificationError listing every missing item.
- A zero-cost model exists ONLY for comparison. It must be requested explicitly, and
  every report labels it "comparison only, not a headline result".
- `spread_multiplier` supports the cost-stress tests (1.5x, 2x) required later.
- Each component remembers its `source_category` (actual_historical, broker_specification,
  user_assumption or stress_test), so reports can say what kind of number was used.

Swap (overnight financing)
--------------------------
Swap is charged once per rollover the position is held through. The rollover happens
daily at `rollover_time` on the broker's server clock. The trading day a rollover closes
is taken as the calendar day just before the rollover moment, so a 00:00 rollover closes
the previous day and a 23:59 rollover closes the same day. Rollovers that close a
Saturday or Sunday are not charged. The rollover closing `triple_swap_day` is charged 3x.
This convention is an ASSUMPTION that must be checked against the broker's rules
(docs/DECISIONS.md).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

import pandas as pd

from marketlab.config import InstrumentSpec
from marketlab.instruments.model import InstrumentModel, MissingSpecificationError, require
from marketlab.timeutils import ServerClock, utc_to_server

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class CostDataError(Exception):
    """A bar lacks data the cost model needs (e.g. no spread value with the historical model)."""


@dataclass(frozen=True)
class CostScenario:
    name: str = "base"
    spread_multiplier: float = 1.0
    zero_cost: bool = False  # comparison only, never a headline result

    def __post_init__(self) -> None:
        if self.spread_multiplier <= 0:
            raise ValueError("spread_multiplier must be positive")


class CostModel:
    def __init__(
        self,
        spec: InstrumentSpec,
        instrument: InstrumentModel,
        clock: Optional[ServerClock],
        scenario: CostScenario = CostScenario(),
    ) -> None:
        self.spec = spec
        self.instrument = instrument
        self.clock = clock
        self.scenario = scenario
        if scenario.zero_cost:
            return
        c, s, sl, sw = spec.commission, spec.spread, spec.slippage, spec.swap
        values: dict[str, object] = {
            "commission.type": c.type,
            "commission.source_category": c.source_category,
            "spread.model": s.model,
            "spread.source_category": s.source_category,
            "slippage.points": sl.points,
            "slippage.source_category": sl.source_category,
            "swap.method": sw.method,
            "swap.long": sw.long,
            "swap.short": sw.short,
            "swap.source_category": sw.source_category,
            "broker_server_timezone (config/sessions.yaml)": clock,
        }
        if c.type != "none":
            values["commission.amount"] = c.amount
            values["commission.currency"] = c.currency
        if s.model == "fixed_points":
            values["spread.fixed_points"] = s.fixed_points
        if not sw.is_swap_free():  # a swap-free account never reaches a rollover calculation
            values["swap.triple_swap_day"] = sw.triple_swap_day
            values["swap.rollover_time"] = sw.rollover_time
        require(values, "trading costs")
        if c.type != "none" and c.currency != instrument.account_currency:
            raise MissingSpecificationError(
                f"commission currency {c.currency} differs from account currency {instrument.account_currency}; "
                "currency conversion is not supported"
            )
        if sw.method == "percent_per_year":
            raise MissingSpecificationError(
                "swap method 'percent_per_year' needs a day-count convention that is not configured; "
                "not supported yet"
            )

    # -- descriptions for reports ---------------------------------------------------

    def describe(self) -> dict[str, object]:
        if self.scenario.zero_cost:
            return {"scenario": self.scenario.name, "zero_cost": True,
                    "label": "ZERO-COST COMPARISON ONLY - not a headline result"}
        s = self.spec
        return {
            "scenario": self.scenario.name,
            "zero_cost": False,
            "spread": {"model": s.spread.model, "fixed_points": s.spread.fixed_points,
                       "multiplier": self.scenario.spread_multiplier, "source_category": s.spread.source_category},
            "slippage": {"points_per_market_fill": s.slippage.points, "source_category": s.slippage.source_category},
            "commission": {"type": s.commission.type, "amount": s.commission.amount,
                           "currency": s.commission.currency, "source_category": s.commission.source_category},
            "swap": {"method": s.swap.method, "long": s.swap.long, "short": s.swap.short,
                     "triple_swap_day": s.swap.triple_swap_day, "rollover_time": s.swap.rollover_time,
                     "server_clock": self.clock.spec if self.clock else None,
                     "source_category": s.swap.source_category},
            "instrument_verification_status": s.verification_status,
            "specification_source": s.specification_source,
        }

    # -- per-fill costs --------------------------------------------------------------

    def spread_price(self, bar_spread_points: float) -> float:
        """Spread for one bar, in price units (ask = bid + this)."""
        if self.scenario.zero_cost:
            return 0.0
        if self.spec.spread.model == "fixed_points":
            points = self.spec.spread.fixed_points
        else:
            if bar_spread_points is None or (isinstance(bar_spread_points, float) and math.isnan(bar_spread_points)):
                raise CostDataError("spread model is historical_bid_ask but a bar has no spread value")
            points = bar_spread_points
        return float(points) * self.instrument.point * self.scenario.spread_multiplier  # type: ignore[arg-type]

    def slippage_price(self) -> float:
        """Adverse slippage per market or stop fill, in price units. Limit (take-profit) fills get none."""
        if self.scenario.zero_cost:
            return 0.0
        return float(self.spec.slippage.points) * self.instrument.point  # type: ignore[arg-type]

    def commission_money(self, lots: float) -> float:
        """Commission for a full round trip (open + close), in account currency."""
        if self.scenario.zero_cost or self.spec.commission.type == "none":
            return 0.0
        amount = float(self.spec.commission.amount)  # type: ignore[arg-type]
        per_lot = amount * 2 if self.spec.commission.type == "per_lot_per_side" else amount
        return per_lot * lots

    # -- swap ----------------------------------------------------------------------------

    def rollover_days(self, entry_utc: pd.Timestamp, exit_utc: pd.Timestamp) -> int:
        """Number of charged swap days between entry and exit (triple day counts 3)."""
        if self.scenario.zero_cost or self.spec.swap.is_swap_free():
            return 0
        clock = self.clock
        assert clock is not None
        entry = utc_to_server(pd.Series([entry_utc]), clock).iloc[0]
        exit_ = utc_to_server(pd.Series([exit_utc]), clock).iloc[0]
        hours, minutes = (int(x) for x in self.spec.swap.rollover_time.split(":"))  # type: ignore[union-attr]
        triple = WEEKDAYS.index(self.spec.swap.triple_swap_day)  # type: ignore[arg-type]
        days = 0
        day = entry.normalize()
        while day <= exit_.normalize() + timedelta(days=1):
            moment = day + timedelta(hours=hours, minutes=minutes)
            if entry < moment <= exit_:
                trading_day = (moment - timedelta(minutes=1)).weekday()
                if trading_day < 5:
                    days += 3 if trading_day == triple else 1
            day += timedelta(days=1)
        return days

    def swap_money(self, direction: str, lots: float, entry_utc: pd.Timestamp, exit_utc: pd.Timestamp) -> tuple[float, int]:
        """(signed swap in account currency, charged days). Negative = paid by the trader."""
        days = self.rollover_days(entry_utc, exit_utc)
        if days == 0:
            return 0.0, 0
        sw = self.spec.swap
        rate = float(sw.long if direction == "long" else sw.short)  # type: ignore[arg-type]
        if sw.method == "points":
            per_day = self.instrument.price_to_money(rate * self.instrument.point, lots)
        else:  # money_per_lot
            per_day = rate * lots
        return per_day * days, days
