"""Plain-English explanations of results: every sentence's number and tone, against hand-worked values."""

from __future__ import annotations

import pytest
from datetime import date

from marketlab.config import AcceptanceCriteria
from marketlab.research.explain import break_even_win_rate, explain_run, explain_verdict

CRITERIA = AcceptanceCriteria(status="fixed", fixed_on=date(2026, 12, 23), min_trades=100, min_profit_factor=1.2, min_expectancy_r=0.01,
                              max_drawdown_percent=25.0)

# 120 trades; won 40% with an average win of 150 and an average loss of -80.
LOSING_AFTER_COSTS = {"trades": 120, "net_profit": -260.0, "return_percent": -2.6, "net_profit_before_costs": 340.0,
                      "cost_share_of_gross_move": 1.7647, "expectancy_r": -0.022, "profit_factor": 0.97,
                      "win_rate": 0.40, "average_win": 150.0, "average_loss": -80.0, "max_drawdown_percent": 18.4,
                      "ambiguous_trades": 3, "ambiguous_percent": 2.5}


def _texts(lines):
    return [(line.tone, line.text) for line in lines]


def test_break_even_win_rate_hand_calculated() -> None:
    # 80 / (150 + 80) = 0.3478...: at that win rate 0.3478 x 150 = 0.6522 x 80 = 52.17 either way.
    assert break_even_win_rate(150.0, -80.0) == pytest.approx(80 / 230)
    assert break_even_win_rate(None, -80.0) is None and break_even_win_rate(150.0, 0.0) is None
    assert break_even_win_rate(0.0, -80.0) is None


def test_a_run_that_costs_turned_into_a_loss() -> None:
    got = _texts(explain_run(LOSING_AFTER_COSTS, CRITERIA, ci=(-0.09, 0.05)))
    assert got == [
        ("good", "120 trades: enough to judge, by the fixed rule of at least 100."),
        ("bad", "After every cost it lost 260.00 USD (-2.6% of the starting balance)."),
        ("bad", "Before costs it would have made 340.00 USD; costs took 600.00 USD, 176% of the price movement it "
                "traded and turned the gain into a loss."),
        ("bad", "An average trade lost 0.022 R: about 2.2 for every 100 risked (the fixed rule needs at least +0.01 R)."),
        ("caution", "The 95% range for that average, -0.090 to +0.050 R, includes zero: the true average could be a "
                    "gain or a loss, so the result could be luck."),
        ("bad", "Profit factor 0.97: winning trades made 0.97 for every 1 that losing trades lost (the fixed rule "
                "needs at least 1.2)."),
        ("good", "It won 40% of trades. With an average win of 150.00 USD and an average loss of 80.00 USD, it needs "
                 "to win more than 35% to make money."),
        ("good", "The balance fell at most 18.4% below a previous high (the fixed limit is 25%)."),
        ("caution", "3 trade(s) (2.5%) reached both the stop and the target inside one bar, so the order is unknown; "
                    "each was counted as a loss (the cautious choice)."),
    ]


def test_boundaries_meet_the_rule_exactly() -> None:
    m = {"trades": 100, "expectancy_r": 0.01, "profit_factor": 1.2, "max_drawdown_percent": 25.0}
    tones = [line.tone for line in explain_run(m, CRITERIA)]
    assert tones == ["good", "good", "good", "good"]
    m = {"trades": 99, "expectancy_r": 0.0099, "profit_factor": 1.19, "max_drawdown_percent": 25.01}
    assert [line.tone for line in explain_run(m, CRITERIA)] == ["caution", "bad", "bad", "bad"]


def test_without_criteria_no_rule_is_claimed() -> None:
    lines = explain_run({"trades": 12, "expectancy_r": 0.1, "profit_factor": 1.5, "max_drawdown_percent": 40.0})
    assert _texts(lines) == [
        ("caution", "Only 12 trades: too few for a reliable conclusion."),
        ("good", "An average trade made 0.100 R: about 10.0 for every 100 risked."),
        ("good", "Profit factor 1.50: winning trades made 1.50 for every 1 that losing trades lost."),
        ("neutral", "The balance fell at most 40.0% below a previous high."),
    ]
    assert all("fixed" not in line.text for line in lines)


def test_ranges_entirely_above_or_below_zero_and_costs_that_did_not_flip_the_result() -> None:
    m = {"trades": 200, "net_profit": 500.0, "net_profit_before_costs": 900.0}
    got = _texts(explain_run(m, CRITERIA, ci=(0.001, 0.08)))
    assert ("neutral", "Before costs the result was 900.00 USD; costs took 400.00 USD.") in got
    assert any(t == "good" and "entirely above zero" in x for t, x in got)
    assert any(t == "bad" and "entirely below zero: even its best end is a loss" in x
               for t, x in _texts(explain_run(m, CRITERIA, ci=(-0.08, -0.001))))
    assert not any("95% range" in x for _, x in _texts(explain_run(m, CRITERIA, ci=(None, None))))


def test_no_trades_and_verdict_meanings() -> None:
    assert _texts(explain_run({"trades": 0}, CRITERIA)) == [
        ("caution", "This run made no trades, so it says nothing about whether the strategy works.")]
    assert explain_verdict("PASS").startswith("PASS: every fixed rule was met") and "not a promise" in explain_verdict("PASS")
    assert explain_verdict("FAIL").startswith("FAIL:") and explain_verdict(None).startswith("No verdict")
    assert explain_verdict("ODD") == "ODD: no explanation is recorded for this verdict."


def test_more_boundaries_a_range_starting_at_zero_30_trades_and_a_low_win_rate() -> None:
    m = {"trades": 200}
    assert explain_run(m, CRITERIA, ci=(0.0, 0.05))[-1].tone == "caution"            # zero is inside the range
    assert explain_run({"trades": 30}) == []                                           # 30 is not "too few"
    assert explain_run({"trades": 29})[0].text == "Only 29 trades: too few for a reliable conclusion."
    # Break-even 80 / 230 = 34.8%: winning 34% loses money.
    low = explain_run({"trades": 200, "win_rate": 0.34, "average_win": 150.0, "average_loss": -80.0}, CRITERIA)
    assert low[-1].tone == "bad" and "needs to win more than 35%" in low[-1].text
