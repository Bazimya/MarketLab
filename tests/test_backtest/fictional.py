"""A FICTIONAL instrument and cost setup used only by tests.

These numbers are chosen to make hand calculation easy. They are NOT real broker
specifications for XAUUSD and must never be copied into config/instruments.yaml.

    tick_size 0.01, tick_value 1.00 USD per lot   -> 1.00 price move = 100 USD per lot
    price_precision 2                              -> 1 point = 0.01
    spread 20 points fixed                         -> 0.20
    slippage 5 points per market/stop fill         -> 0.05
    commission 3.50 USD per lot per side           -> 7.00 USD per lot round trip
    swap: long -50 points, short +20 points per day; triple on Wednesday; rollover 00:00 server (UTC)
"""

from __future__ import annotations

import copy

import pandas as pd

from marketlab.config import InstrumentSpec
from marketlab.instruments.costs import CostModel, CostScenario
from marketlab.instruments.model import InstrumentModel
from marketlab.timeutils import ServerClock

SPEC_DATA = {
    "symbol": "XAUUSD",
    "description": "FICTIONAL test instrument",
    "broker": {"name": "Fictional", "server": "Test", "account_currency": "USD"},
    "specification_source": "unit-test fixture (fictional)",
    "verification_status": "assumed",
    "contract_size": 100.0,
    "tick_size": 0.01,
    "tick_value": 1.0,
    "price_precision": 2,
    "min_lot": 0.01,
    "max_lot": 50.0,
    "volume_step": 0.01,
    "commission": {"type": "per_lot_per_side", "amount": 3.5, "currency": "USD", "source_category": "user_assumption"},
    "spread": {"model": "fixed_points", "fixed_points": 20.0, "source_category": "user_assumption"},
    "slippage": {"points": 5.0, "source_category": "user_assumption"},
    "swap": {"method": "points", "long": -50.0, "short": 20.0, "triple_swap_day": "wednesday",
             "rollover_time": "00:00", "source_category": "user_assumption"},
}
CLOCK = ServerClock("Etc/UTC")


def spec(**changes) -> InstrumentSpec:
    data = copy.deepcopy(SPEC_DATA)
    for key, value in changes.items():
        data[key] = value
    return InstrumentSpec.model_validate(data)


def models(scenario: CostScenario = CostScenario(), **changes) -> tuple[InstrumentModel, CostModel]:
    s = spec(**changes)
    instrument = InstrumentModel.from_spec(s)
    return instrument, CostModel(s, instrument, CLOCK, scenario)


def bars(rows) -> pd.DataFrame:
    """rows: (UTC time, open, high, low, close). Spread column left empty (fixed spread model)."""
    df = pd.DataFrame(rows, columns=["time_utc", "open", "high", "low", "close"])
    df["time_utc"] = pd.to_datetime(df["time_utc"]).dt.tz_localize("UTC")
    df["spread"] = float("nan")
    return df


def ts(value: str) -> pd.Timestamp:
    return pd.Timestamp(value, tz="UTC")
