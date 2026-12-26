"""Account risk limits: may one more trade be opened without breaking the owner's limits?

One trade's size is worked out by marketlab/risk/sizing.py. This file looks at the whole account at once:

    open risk         = the money lost if every open trade hits its stop from where it stands now
    exposure          = the value of every open position plus the new one (price x contract x lots), as a
                        multiple of the balance: how much gold the account controls, whatever the stops say
    loss today        = today's closed trades' net result, if it is a loss (a profit gives no extra room)
    worst case today  = loss today + open risk + the new trade's risk

The new trade is refused when:
  - an open trade has no stop (its risk has no limit, so no total can be worked out);
  - the number of open trades would go above `max_open_positions`;
  - open risk + the new trade's risk would go above `max_open_risk_percent` of the balance;
  - exposure would go above `max_exposure_multiple` times the balance (a very tight stop gives a very large
    position for the same risk; a price gap through the stop then costs far more than planned);
  - the worst case today would go above `daily_loss_limit_percent` of the balance
    (and, said separately, when today's closed trades alone have already reached it).
A limit that is not set is a refusal too: an unset limit is never read as "no limit".

Reaching a limit exactly is allowed; going above it is not. Every figure is passed in already worked out with the
configured contract and costs (marketlab/live/approvals.py), so this file only adds up and compares.

It never suggests a larger trade to win back a loss: a loss only ever reduces the room left.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

TOLERANCE = 1e-9


@dataclass(frozen=True)
class Limits:
    daily_loss_limit_percent: Optional[float]
    max_open_risk_percent: Optional[float]
    max_open_positions: Optional[int]
    max_exposure_multiple: Optional[float] = None


@dataclass(frozen=True)
class OpenPosition:
    trade_id: int
    risk: Optional[float]            # money lost if the stop is hit from here; None = the trade has no stop
    value: float = 0.0               # what the position is worth: entry price x contract x lots


@dataclass
class AccountCheck:
    balance: float
    open_positions: int
    open_risk: float                 # trades without a stop are not in this total; they are refused instead
    without_stop: list[int]
    loss_today: float                # 0 or more
    new_risk: float
    worst_case_today: float
    daily_limit: Optional[float]     # in money
    open_risk_limit: Optional[float]
    max_positions: Optional[int]
    exposure: float = 0.0            # open positions + the new one, in money
    exposure_limit: Optional[float] = None
    refusals: list[str] = field(default_factory=list)

    @property
    def exposure_multiple(self) -> Optional[float]:
        return self.exposure / self.balance if self.balance > 0 else None

    @property
    def ok(self) -> bool:
        return not self.refusals

    @property
    def room_today(self) -> Optional[float]:
        """Money that may still be put at risk today before the daily limit (never below 0)."""
        if self.daily_limit is None:
            return None
        return max(self.daily_limit - self.loss_today - self.open_risk, 0.0)


def check_account(balance: float, positions: list[OpenPosition], realised_today: float, new_risk: float,
                  limits: Limits, new_value: float = 0.0) -> AccountCheck:
    """`realised_today`: the net result (profit + commission + swap) of trades closed today, signed."""
    refusals: list[str] = []
    if balance <= 0:
        refusals.append("Enter your account balance (above 0): the limits are percentages of it.")
    for name, value in (("daily_loss_limit_percent", limits.daily_loss_limit_percent),
                        ("max_open_risk_percent", limits.max_open_risk_percent),
                        ("max_open_positions", limits.max_open_positions),
                        ("max_exposure_multiple", limits.max_exposure_multiple)):
        if value is None:
            refusals.append(f"The account limit {name} is not set in config/research.yaml.")

    without_stop = [p.trade_id for p in positions if p.risk is None]
    open_risk = sum(p.risk for p in positions if p.risk is not None)
    loss_today = max(-realised_today, 0.0)
    worst = loss_today + open_risk + new_risk
    base = max(balance, 0.0)
    daily = base * limits.daily_loss_limit_percent / 100 if limits.daily_loss_limit_percent is not None else None
    open_limit = base * limits.max_open_risk_percent / 100 if limits.max_open_risk_percent is not None else None

    if without_stop:
        refusals.append("Open trade(s) " + ", ".join(str(t) for t in without_stop) + " have no stop loss recorded, so "
                        "the money at risk has no limit. Record the stop in the trade journal first.")
    if limits.max_open_positions is not None and len(positions) + 1 > limits.max_open_positions:
        refusals.append(f"You have {len(positions)} open trade(s); the limit is {limits.max_open_positions} at a time.")
    if open_limit is not None and open_risk + new_risk > open_limit + TOLERANCE:
        refusals.append(f"Open risk would be {open_risk + new_risk:.2f} USD ({open_risk:.2f} open + {new_risk:.2f} "
                        f"new), above the limit of {open_limit:.2f} USD ({limits.max_open_risk_percent:g}% of "
                        "the balance).")
    exposure = sum(p.value for p in positions) + new_value
    exposure_limit = base * limits.max_exposure_multiple if limits.max_exposure_multiple is not None else None
    if exposure_limit is not None and exposure > exposure_limit + TOLERANCE:
        refusals.append(f"Open positions would be worth {exposure:,.2f} USD, {exposure / base:.1f} times the balance "
                        f"(limit {limits.max_exposure_multiple:g} times, {exposure_limit:,.2f} USD).")
    if daily is not None:
        if loss_today >= daily - TOLERANCE and loss_today > 0:
            refusals.append(f"Today's closed trades have lost {loss_today:.2f} USD, which has reached the daily limit "
                            f"of {daily:.2f} USD ({limits.daily_loss_limit_percent:g}%). No new trade until tomorrow "
                            "(the broker's day).")
        elif worst > daily + TOLERANCE:
            refusals.append(f"If this trade and every open trade hit their stops, today's loss would be {worst:.2f} "
                            f"USD, above the daily limit of {daily:.2f} USD ({limits.daily_loss_limit_percent:g}%).")
    return AccountCheck(balance=balance, open_positions=len(positions), open_risk=open_risk,
                        without_stop=without_stop, loss_today=loss_today, new_risk=new_risk, worst_case_today=worst,
                        daily_limit=daily, open_risk_limit=open_limit, max_positions=limits.max_open_positions,
                        exposure=exposure, exposure_limit=exposure_limit, refusals=refusals)
