"""Contract maths and cost model, with hand-calculated values (fictional instrument, see fictional.py)."""

from __future__ import annotations

import pytest

from marketlab.config import load_config
from marketlab.instruments.costs import CostDataError, CostModel, CostScenario
from marketlab.instruments.model import InstrumentModel, MissingSpecificationError
from tests.test_backtest.fictional import CLOCK, SPEC_DATA, models, spec, ts


def test_price_to_money() -> None:
    instrument, _ = models()
    # 1.40 / 0.01 * 1.00 * 0.71 = 99.40
    assert instrument.price_to_money(1.40, 0.71) == pytest.approx(99.40)
    assert instrument.point == pytest.approx(0.01)


def test_lots_always_round_down() -> None:
    instrument, _ = models()
    assert instrument.round_lots_down(0.7142857) == 0.71
    assert instrument.round_lots_down(0.71) == 0.71  # exact step survives float noise
    assert instrument.round_lots_down(0.009) == 0.0


def test_real_project_config_matches_the_justmarkets_specification() -> None:
    """Values from the owner's Specification-window screenshots, 2026-12-23 (docs/DECISIONS.md)."""
    xau = load_config().instruments.instruments["XAUUSD"]
    model = InstrumentModel.from_spec(xau)
    assert (xau.broker.name, xau.broker.account_currency, xau.verification_status) == ("JustMarkets", "USD", "user_provided")
    assert (xau.contract_size, xau.tick_size, xau.tick_value, xau.min_lot, xau.max_lot, xau.volume_step) == (
        100, 0.01, 1.0, 0.01, 100, 0.01)
    assert model is not None and xau.swap.is_swap_free()


def test_missing_costs_are_never_zero() -> None:
    s = spec(slippage={"points": None, "source_category": None})
    instrument = InstrumentModel.from_spec(s)
    with pytest.raises(MissingSpecificationError, match="slippage.points"):
        CostModel(s, instrument, CLOCK)


def test_unknown_server_clock_blocks_costs() -> None:
    s = spec()
    with pytest.raises(MissingSpecificationError, match="broker_server_timezone"):
        CostModel(s, InstrumentModel.from_spec(s), None)


def test_zero_cost_model_needs_nothing_and_is_labelled() -> None:
    s = spec(slippage={"points": None, "source_category": None})
    model = CostModel(s, InstrumentModel.from_spec(s), None, CostScenario("zero", zero_cost=True))
    assert model.spread_price(20) == 0 and model.commission_money(1) == 0
    assert "COMPARISON ONLY" in model.describe()["label"]


def test_commission_currency_must_match_account() -> None:
    s = spec(commission={**SPEC_DATA["commission"], "currency": "EUR"})
    with pytest.raises(MissingSpecificationError, match="currency"):
        CostModel(s, InstrumentModel.from_spec(s), CLOCK)


def test_spread_fixed_historical_and_stress() -> None:
    _, fixed = models()
    assert fixed.spread_price(999) == pytest.approx(0.20)  # fixed model ignores the bar value
    _, stressed = models(CostScenario("stress", spread_multiplier=1.5))
    assert stressed.spread_price(0) == pytest.approx(0.30)
    _, historical = models(spread={"model": "historical_bid_ask", "fixed_points": None, "source_category": "actual_historical"})
    assert historical.spread_price(35) == pytest.approx(0.35)
    with pytest.raises(CostDataError):
        historical.spread_price(float("nan"))


def test_slippage_and_commission() -> None:
    _, costs = models()
    assert costs.slippage_price() == pytest.approx(0.05)
    assert costs.commission_money(0.71) == pytest.approx(4.97)  # 3.5 * 2 * 0.71
    _, round_turn = models(commission={**SPEC_DATA["commission"], "type": "per_lot_round_turn", "amount": 7.0})
    assert round_turn.commission_money(1.0) == pytest.approx(7.0)


def test_swap_days_midweek_with_triple() -> None:
    _, costs = models()
    # Entry Tue 2024-01-16 23:00, exit Thu 2024-01-18 01:00.
    # Rollovers: Wed 00:00 closes Tuesday (1), Thu 00:00 closes Wednesday = triple (3) -> 4 days.
    assert costs.rollover_days(ts("2024-01-16 23:00"), ts("2024-01-18 01:00")) == 4
    money, days = costs.swap_money("long", 1.0, ts("2024-01-16 23:00"), ts("2024-01-18 01:00"))
    # -50 points * 0.01 = -0.50 per day -> -0.50 / 0.01 * 1.00 * 1 lot = -50 USD per day; 4 days = -200
    assert (money, days) == (pytest.approx(-200.0), 4)
    money, _ = costs.swap_money("short", 0.5, ts("2024-01-16 23:00"), ts("2024-01-18 01:00"))
    assert money == pytest.approx(40.0)  # +20 points -> +20 USD/lot/day * 0.5 lot * 4


def test_swap_over_weekend() -> None:
    _, costs = models()
    # Fri 2024-01-19 20:00 -> Mon 2024-01-22 01:00: Sat 00:00 closes Friday (1); Sun/Mon 00:00 close weekend days (0)
    assert costs.rollover_days(ts("2024-01-19 20:00"), ts("2024-01-22 01:00")) == 1


def test_no_swap_intraday() -> None:
    _, costs = models()
    assert costs.rollover_days(ts("2024-01-16 10:00"), ts("2024-01-16 15:00")) == 0


def test_percent_swap_is_refused_not_guessed() -> None:
    s = spec(swap={**SPEC_DATA["swap"], "method": "percent_per_year"})
    with pytest.raises(MissingSpecificationError, match="day-count"):
        CostModel(s, InstrumentModel.from_spec(s), CLOCK)


SWAP_FREE = {"method": "points", "long": 0, "short": 0, "triple_swap_day": None, "rollover_time": None,
             "source_category": "broker_specification"}


def test_swap_free_account_needs_no_rollover_details_and_charges_nothing() -> None:
    _, costs = models(swap=SWAP_FREE)
    assert costs.rollover_days(ts("2024-01-16 23:00"), ts("2024-01-18 01:00")) == 0
    assert costs.swap_money("long", 1.0, ts("2024-01-16 23:00"), ts("2024-01-18 01:00")) == (0.0, 0)


def test_nonzero_swap_still_needs_rollover_details() -> None:
    s = spec(swap={**SWAP_FREE, "long": -1.0})
    with pytest.raises(MissingSpecificationError, match="swap.triple_swap_day.*swap.rollover_time"):
        CostModel(s, InstrumentModel.from_spec(s), CLOCK)
