"""The strategy library: plain-English cards for every strategy MarketLab knows about.

The cards only SUMMARISE the frozen rules documents (docs/STRATEGY_RULES*.md), which stay the authority.
They change no rule. Parameter values are read from each module's DEFAULT_PARAMS, so a card can't drift
from the code that runs.

Blackswan's EDGE Strategy v2.1 is listed so its status is visible: its rules could not be recovered
(docs/STRATEGY_DISCOVERY.md), so nothing about it is implemented, and no rule is invented for it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from marketlab.strategies import APPROVED_STRATEGIES, mlh1, mlh2, mlh3


@dataclass(frozen=True)
class StrategyCard:
    key: str
    name: str
    version: Optional[str]
    status: str                  # what it is, research-wise
    implementation: str
    provenance: str
    instruments: tuple[str, ...]
    timeframe: Optional[str]
    summary: str
    conditions: tuple[str, ...] = ()
    entry: tuple[str, ...] = ()
    exit: tuple[str, ...] = ()
    risk: tuple[str, ...] = ()
    rules_doc: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    sensitivity: dict[str, Any] = field(default_factory=dict)
    runnable: bool = False


_HYPOTHESIS = "Approved research hypothesis (owner-approved, frozen)"
_IMPLEMENTED = "Implemented and tested (look-ahead tests included)"
_SIZING = "Position size comes from the risk settings (risk % of balance), never from the strategy."


def _p(module, key):  # a default parameter, as the code runs it
    return module.DEFAULT_PARAMS[key]


CARDS: tuple[StrategyCard, ...] = (
    StrategyCard(
        key=mlh1.NAME, name="MLH-1 · London opening-range breakout", version=mlh1.VERSION, status=_HYPOTHESIS,
        implementation=_IMPLEMENTED,
        provenance=("A new MarketLab hypothesis drafted by Claude at the owner's request and approved on 2026-12-22. "
                    "Not EDGE v2.1 and not a reconstruction of it. Borrows only the general opening-range breakout "
                    "idea from public trading literature."),
        instruments=("XAUUSD",), timeframe=mlh1.TIMEFRAME,
        summary="Trade the first close outside the London opening-hour range, in the breakout direction.",
        conditions=(
            f"Opening range: high and low of the M15 bars from {_p(mlh1, 'range_start')} for "
            f"{_p(mlh1, 'range_minutes')} minutes (London time). Every bar of it must be present.",
            f"Skip the day if the range is narrower than {_p(mlh1, 'min_range_atr')} × ATR({_p(mlh1, 'atr_period')}) "
            "of completed M15 bars.",
            "No news, trend or weekday filter.",
        ),
        entry=(
            f"Signal: the first bar opening after the range and before {_p(mlh1, 'entry_window_end')} London whose "
            "close is above the range high (buy) or below the range low (sell). One trade a day.",
            "Entry at the open of the next bar, with spread and slippage.",
        ),
        exit=(
            "Stop loss: the opposite side of the range.",
            f"Take profit: {_p(mlh1, 'reward_risk')} × the risk distance from the signal close.",
            f"Time exit: still open at {_p(mlh1, 'exit_time')} London → closed at the next bar's open.",
        ),
        risk=(f"Planned reward-to-risk {_p(mlh1, 'reward_risk')} : 1.", _SIZING),
        rules_doc="docs/STRATEGY_RULES.md", params=dict(mlh1.DEFAULT_PARAMS), sensitivity=dict(mlh1.SENSITIVITY_GRID),
        runnable=True,
    ),
    StrategyCard(
        key=mlh2.NAME, name="MLH-2 · Daily trend, one London-session trade", version=mlh2.VERSION, status=_HYPOTHESIS,
        implementation=_IMPLEMENTED,
        provenance=("A new MarketLab hypothesis drafted by Claude and approved by the owner on 2026-12-23. "
                    "Not EDGE v2.1. Uses the common idea of trading with a multi-week moving-average trend."),
        instruments=("XAUUSD",), timeframe=mlh2.TIMEFRAME,
        summary="Each weekday morning, take one trade in the direction of the 20-day trend and close it in the afternoon.",
        conditions=(
            f"Daily bars built from M15 bars; a trading day ends at {_p(mlh2, 'day_end')} New York. Only completed "
            "days are used.",
            f"Trend: last completed daily close above (buy) or below (sell) the average of the last "
            f"{_p(mlh2, 'trend_days')} completed daily closes. Exactly equal → no trade.",
        ),
        entry=(
            f"Signal at {_p(mlh2, 'entry_time')} London from the close of the bar before it; entry at the next "
            "bar's open, with spread and slippage. One trade a day.",
        ),
        exit=(
            f"Stop loss: {_p(mlh2, 'stop_atr')} × daily ATR({_p(mlh2, 'atr_days')}) from the signal close.",
            "No profit target.",
            f"Time exit at {_p(mlh2, 'exit_time')} London, so no position is held overnight.",
        ),
        risk=("No fixed reward-to-risk: winners are cut by the time exit.", _SIZING),
        rules_doc="docs/STRATEGY_RULES_MLH2.md", params=dict(mlh2.DEFAULT_PARAMS), sensitivity=dict(mlh2.SENSITIVITY_GRID),
        runnable=True,
    ),
    StrategyCard(
        key=mlh3.NAME, name="MLH-3 · Failed break of the previous day's high or low", version=mlh3.VERSION,
        status=_HYPOTHESIS, implementation=_IMPLEMENTED,
        provenance=("A new MarketLab hypothesis drafted by Claude and approved by the owner on 2026-12-23. "
                    "Not EDGE v2.1. Uses the common 'failed breakout' reversal idea."),
        instruments=("XAUUSD",), timeframe=mlh3.TIMEFRAME,
        summary="When price breaks yesterday's high or low and quickly closes back inside, trade the reversal.",
        conditions=(
            "Previous day's high and low from the last completed trading day (day ends 17:00 New York).",
            f"Only bars opening from {_p(mlh3, 'window_start')} to {_p(mlh3, 'window_end')} London are used.",
        ),
        entry=(
            "Sell: a bar's high goes above yesterday's high, then within "
            f"{_p(mlh3, 'failure_bars')} more bars a bar closes back below it. Buy: the mirror image at yesterday's low.",
            "Entry at the next bar's open. One trade a day; if both sides signal on the same bar, the day is skipped.",
        ),
        exit=(
            "Stop loss: the extreme of the failed break (highest high or lowest low from the break to the signal).",
            f"Take profit: {_p(mlh3, 'reward_risk')} × the risk distance from the signal close.",
            f"Time exit at {_p(mlh3, 'exit_time')} London.",
        ),
        risk=(f"Planned reward-to-risk {_p(mlh3, 'reward_risk')} : 1.", _SIZING),
        rules_doc="docs/STRATEGY_RULES_MLH3.md", params=dict(mlh3.DEFAULT_PARAMS), sensitivity=dict(mlh3.SENSITIVITY_GRID),
        runnable=True,
    ),
    StrategyCard(
        key="EDGE-2.1", name="Blackswan's EDGE Strategy v2.1", version="2.1 (claimed)",
        status="Not available: the original rules could not be recovered",
        implementation="Not implemented. Nothing about it is coded, and no rule is invented for it.",
        provenance=("The strategy that started the project. A documented search (docs/STRATEGY_DISCOVERY.md) found no "
                    "authentic source for its rules. If original material turns up, discovery is reopened."),
        instruments=(), timeframe=None,
        summary="Unknown. MarketLab will not test a strategy whose rules are unknown and call the result EDGE v2.1.",
        rules_doc="docs/STRATEGY_DISCOVERY.md", runnable=False,
    ),
)


def cards() -> tuple[StrategyCard, ...]:
    return CARDS


def card(key: str) -> Optional[StrategyCard]:
    return next((c for c in CARDS if c.key == key), None)


def missing_cards() -> list[str]:
    """Approved strategies with no card (a test keeps this empty)."""
    return [name for name in APPROVED_STRATEGIES if card(name) is None]
