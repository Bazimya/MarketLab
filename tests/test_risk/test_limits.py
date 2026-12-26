"""Account risk limits: hand-calculated totals, each refusal, and the exact-boundary cases.

Balance 10,000 USD with the configured defaults: daily limit 3.5% = 350 USD, open risk 2.5% = 250 USD, 2 positions.
"""

from __future__ import annotations

import pytest

from marketlab.config import load_config
from marketlab.risk.limits import Limits, OpenPosition, check_account

LIMITS = Limits(daily_loss_limit_percent=3.5, max_open_risk_percent=2.5, max_open_positions=2,
                max_exposure_multiple=20)


def test_configured_limits_load() -> None:
    a = load_config().research.account
    assert (a.daily_loss_limit_percent, a.max_open_risk_percent, a.max_open_positions,
            a.max_exposure_multiple) == (3.5, 2.5, 2, 20)


def test_nothing_open_allows_a_trade_and_reports_the_room() -> None:
    c = check_account(10_000, [], 0.0, 101.0, LIMITS)
    assert c.ok, c.refusals
    assert (c.daily_limit, c.open_risk_limit, c.max_positions) == (350.0, 250.0, 2)
    assert c.worst_case_today == 101.0 and c.room_today == 350.0


def test_totals_hand_calculated() -> None:
    # One open trade risking 101, today's closed trades lost 80 net, new trade 101.
    c = check_account(10_000, [OpenPosition(1, 101.0)], -80.0, 101.0, LIMITS)
    assert c.ok, c.refusals
    assert c.open_risk == 101.0 and c.loss_today == 80.0
    assert c.worst_case_today == pytest.approx(80 + 101 + 101)          # 282 <= 350
    assert c.room_today == pytest.approx(350 - 80 - 101)                # 169


def test_a_profit_today_gives_no_extra_room() -> None:
    c = check_account(10_000, [], 500.0, 101.0, LIMITS)
    assert c.loss_today == 0.0 and c.worst_case_today == 101.0 and c.room_today == 350.0


def test_too_many_positions() -> None:
    c = check_account(100_000, [OpenPosition(1, 10.0), OpenPosition(2, 10.0)], 0.0, 10.0, LIMITS)
    assert c.refusals == ["You have 2 open trade(s); the limit is 2 at a time."]


def test_open_risk_exactly_at_the_limit_is_allowed_and_one_cent_over_is_not() -> None:
    assert check_account(10_000, [OpenPosition(1, 150.0)], 0.0, 100.0, LIMITS).ok          # 250 = 250
    c = check_account(10_000, [OpenPosition(1, 150.0)], 0.0, 100.01, LIMITS)
    assert len(c.refusals) == 1 and c.refusals[0].startswith("Open risk would be 250.01 USD (150.00 open + 100.01")


def test_daily_worst_case_exactly_at_the_limit_is_allowed_and_one_cent_over_is_not() -> None:
    assert check_account(10_000, [], -250.0, 100.0, LIMITS).ok                              # 350 = 350
    c = check_account(10_000, [], -250.0, 100.01, LIMITS)
    assert len(c.refusals) == 1 and "today's loss would be 350.01 USD, above the daily limit of 350.00" in c.refusals[0]


def test_daily_limit_already_reached_by_closed_trades() -> None:
    c = check_account(10_000, [], -350.0, 1.0, LIMITS)
    assert len(c.refusals) == 1 and "has reached the daily limit of 350.00 USD" in c.refusals[0]
    assert c.room_today == 0.0
    assert not check_account(10_000, [], -349.99, 0.01, LIMITS).refusals                    # 349.99 + 0.01 = 350


def test_an_open_trade_without_a_stop_blocks_everything() -> None:
    c = check_account(10_000, [OpenPosition(7, None)], 0.0, 10.0, LIMITS)
    assert c.without_stop == [7] and c.open_risk == 0.0
    assert len(c.refusals) == 1 and c.refusals[0].startswith("Open trade(s) 7 have no stop loss")


def test_unset_limits_are_refused_never_read_as_no_limit() -> None:
    c = check_account(10_000, [], 0.0, 10.0, Limits(None, None, None, None))
    assert c.refusals == [f"The account limit {n} is not set in config/research.yaml." for n in
                          ("daily_loss_limit_percent", "max_open_risk_percent", "max_open_positions",
                           "max_exposure_multiple")]
    assert c.room_today is None


def test_no_balance() -> None:
    c = check_account(0, [], 0.0, 10.0, LIMITS)
    assert c.refusals[0].startswith("Enter your account balance")


def test_room_left_today_never_goes_below_zero() -> None:
    # Lost 300 today with 100 still open: 50 over the 350 limit, shown as no room, not as -50.
    c = check_account(10_000, [OpenPosition(1, 100.0)], -300.0, 10.0, LIMITS)
    assert c.room_today == 0.0 and not c.ok


def test_exposure_hand_calculated_and_its_boundary() -> None:
    # Balance 10,000, limit 20x = 200,000. One open position worth 120,000 plus a new one of 80,000 = 200,000: allowed.
    c = check_account(10_000, [OpenPosition(1, 50.0, 120_000.0)], 0.0, 50.0, LIMITS, new_value=80_000.0)
    assert c.ok, c.refusals
    assert c.exposure == 200_000.0 and c.exposure_limit == 200_000.0 and c.exposure_multiple == 20.0
    c = check_account(10_000, [OpenPosition(1, 50.0, 120_000.0)], 0.0, 50.0, LIMITS, new_value=80_000.01)
    assert c.refusals == ["Open positions would be worth 200,000.01 USD, 20.0 times the balance (limit 20 times, "
                          "200,000.00 USD)."]


def test_a_trade_without_a_stop_still_counts_toward_exposure() -> None:
    c = check_account(10_000, [OpenPosition(1, None, 150_000.0)], 0.0, 10.0, LIMITS, new_value=60_000.0)
    assert c.exposure == 210_000.0 and any(r.startswith("Open positions would be worth") for r in c.refusals)
