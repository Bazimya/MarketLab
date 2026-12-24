"""Stage 9: the seal on live results (owner decision 2026-12-24), execution quality without results, and results
totals once unsealed. Hand-calculated with the test contract (0.01 = 1 USD per lot)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from marketlab.instruments.model import InstrumentModel
from marketlab.live import journal as j
from marketlab.live import outcomes as oc
from marketlab.research.registry import ExperimentRegistry

GOLD = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 100.0, 0.01, "USD", "test")
START, END = date(2026, 12, 23), date(2027, 6, 30)
T = pd.Timestamp("2026-12-28 08:02", tz="UTC")


# --- the seal ------------------------------------------------------------------------------------------------------------------


def test_sealed_until_the_end_or_a_recorded_early_opening(tmp_path: Path) -> None:
    registry = ExperimentRegistry(tmp_path / "db.sqlite")
    events = lambda: pd.DataFrame(registry.list_holdout_events())                      # noqa: E731
    assert oc.seal_state(events(), START, END, date(2027, 1, 5)).sealed
    assert not oc.seal_state(events(), START, END, date(2027, 7, 1)).sealed              # the forward test is over
    assert oc.seal_state(events(), START, END, END).sealed                               # the last day still counts

    with pytest.raises(oc.OpenRefused, match="exactly"):
        oc.open_early(registry, START, END, "open it", "curious")
    with pytest.raises(oc.OpenRefused, match="reason"):
        oc.open_early(registry, START, END, oc.EARLY_OPEN_CONFIRMATION, "  ")
    assert events().empty                                                               # refusals record nothing

    registry.record_holdout_event("accessed", START, END, "final evaluation of something else")
    assert oc.seal_state(events(), START, END, date(2027, 1, 5)).sealed                  # not an early opening
    registry.record_holdout_event("accessed", date(2026, 2, 17), date(2026, 12, 22), f"{oc.EARLY_OPEN_TAG}: old")
    assert oc.seal_state(events(), START, END, date(2027, 1, 5)).sealed                  # a different holdout
    registry.record_holdout_event("accessed", date(2026, 12, 1), END, f"{oc.EARLY_OPEN_TAG}: same end, other start")
    assert oc.seal_state(events(), START, END, date(2027, 1, 5)).sealed                  # each date must match
    registry.record_holdout_event("accessed", START, date(2027, 3, 31), f"{oc.EARLY_OPEN_TAG}: same start, other end")
    assert oc.seal_state(events(), START, END, date(2027, 1, 5)).sealed

    eid = oc.open_early(registry, START, END, oc.EARLY_OPEN_CONFIRMATION, "checking my fills against results")
    seal = oc.seal_state(events(), START, END, date(2027, 1, 5))
    assert not seal.sealed and f"holdout event {eid}" in seal.reason and "checking my fills" in seal.reason
    row = events().iloc[-1]
    assert row["event_type"] == "accessed" and row["reason"].startswith(oc.EARLY_OPEN_TAG)


# --- execution quality --------------------------------------------------------------------------------------------------------


def _item(direction="long", entry=2000.41, lots=0.20, stop=1995.31, target=2010.31, exit_price=2010.31, profit=198.0,
          commission=-1.40, swap=0.0, strategy="MLH-1", ticket=True, opened=T, setup="S1"):
    trade = dict(direction=direction, opened_at=opened, entry_price=entry, lots=lots, stop=stop, target=target,
                 closed_at=None if exit_price is None else opened + pd.Timedelta(hours=2), exit_price=exit_price,
                 profit=profit, commission=commission, swap=swap, strategy=strategy)
    tk = dict(entry_estimate=2000.31, lots=0.20, stop=1995.31, target=2010.31, balance=10000.0) if ticket else None
    opp = dict(entry_time=pd.Timestamp("2026-12-28 08:00", tz="UTC"),
               exit_at=pd.Timestamp("2026-12-28 16:30", tz="UTC")) if ticket else None
    r = j.review(trade, GOLD, tk, opp)
    r["setup_id"] = setup if ticket else None
    return trade, r


def test_execution_quality_hand_calculated_and_free_of_results() -> None:
    items = [
        _item(),                                                         # fill 0.10 worse, risk 1.02%
        _item(entry=2000.21, exit_price=1995.31, profit=-98.0, setup="S2"),  # fill 0.10 better, risk 0.98%
        _item(ticket=False, strategy=None, stop=None, exit_price=None),  # still open, no ticket, no stop
    ]
    opps = pd.DataFrame({"strategy": ["MLH-1", "MLH-1", "MLH-2"], "setup_id": ["S1", "S2", "S3"],
                         "checks_passed": [1, 1, 1]})
    e = oc.execution(items, opps, max_risk_percent=1.0, commission_configured=False, swap_free=True)
    assert (e["trades"], e["closed"], e["open"], e["from_ticket"], e["without_ticket"]) == (3, 2, 1, 2, 1)
    assert (e["in_window"], e["window_known"]) == (2, 2)
    assert e["fill_mean"] == pytest.approx(0.0, abs=1e-9) and e["fill_worst"] == pytest.approx(0.10)
    assert e["fill_money"] == pytest.approx(0.0, abs=1e-9)                       # +2.00 and -2.00 USD
    assert e["risk_mean"] == pytest.approx(1.0) and e["risk_max"] == pytest.approx(1.02) and e["risk_over_limit"] == 0
    assert e["commission"] == pytest.approx(-2.80) and e["no_stop"] == 1
    assert (e["opportunities"], e["opportunities_taken"]) == (3, 2)
    text = " ".join(e["warnings"])
    assert "settings assume no commission" in text and "had no stop loss" in text
    assert "worse than the ticket expected" not in text                # the average fill was not worse
    # Nothing that measures results: no profit, net, win or R anywhere in the summary.
    assert not any(k in e for k in ("net", "profit", "win_rate", "mean_r", "r_multiple"))
    assert not any(w in text.lower() for w in ("win rate", " r per", "net result"))


def test_execution_warnings_fire_on_their_own_conditions() -> None:
    worse = [_item(entry=2000.51)]                                      # 0.20 worse; risk 5.20 x 20 = 104 = 1.04%
    e = oc.execution(worse, pd.DataFrame(), 1.0, commission_configured=True, swap_free=False)
    assert "0.20 per ounce worse" in " ".join(e["warnings"]) and e["risk_over_limit"] == 0
    big = [_item(lots=0.25)]                                            # 5.10 x 25 = 127.50 = 1.275% > 1.05%
    e = oc.execution(big, pd.DataFrame(), 1.0, commission_configured=True, swap_free=True)
    assert e["risk_over_limit"] == 1 and "risked more than" in " ".join(e["warnings"])
    swapped = [_item(swap=-3.0)]
    assert "swap-free account" in " ".join(oc.execution(swapped, pd.DataFrame(), 1.0, True, True)["warnings"])
    assert "swap-free account" not in " ".join(oc.execution(swapped, pd.DataFrame(), 1.0, True, False)["warnings"])


# --- results (only once unsealed) ------------------------------------------------------------------------------------------------


def test_results_by_strategy_hand_calculated() -> None:
    items = [
        _item(),                                                                   # net 196.60, R 196.60/102 = 1.927
        _item(entry=2000.21, exit_price=1995.31, profit=-98.0, setup="S2"),        # net -99.40, R -99.40/98 = -1.014
        _item(strategy="MLH-2", setup="S3", exit_price=2000.41, profit=0.0, commission=0.0),   # net 0.00: not a win
        _item(ticket=False, strategy=None, exit_price=None),                        # open: left out
    ]
    table = oc.results(items, min_trades=30).set_index("group")
    assert list(table.index) == ["MLH-1", "MLH-2", "All trades"]
    m1 = table.loc["MLH-1"]
    assert (m1["trades"], m1["wins"], m1["win_rate"]) == (2, 1, 0.5)
    assert m1["net"] == pytest.approx(97.2)
    assert m1["mean_r"] == pytest.approx((196.6 / 102.0 - 99.4 / 98.0) / 2)
    assert m1["ci_low"] <= m1["mean_r"] <= m1["ci_high"] and not m1["enough"]
    assert table.loc["MLH-2", "wins"] == 0 and pd.isna(table.loc["MLH-2", "ci_low"])     # one trade: no range
    assert table.loc["All trades", "trades"] == 3
    assert oc.results([]).empty
