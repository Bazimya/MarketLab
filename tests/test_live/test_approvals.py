"""Trade approval (Priority 4): the account check from the journal (hand-calculated), the broker's day, the
append-only decision record, and that approving can't reach the network.

Contract and costs as configured (XAUUSD.m): 0.01 = 1 USD per lot, slippage 0.05, no commission. Server clock
Europe/Athens (UTC+2 in winter), as in config/sessions.yaml.
"""

from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from marketlab.config import DEFAULT_CONFIG_DIR, load_config
from marketlab.live import approvals as ap
from marketlab.live import journal as j
from marketlab.live import opportunities as op
from marketlab.live import preparation as prep
from marketlab.live import scanner
from marketlab.risk.limits import Limits
from marketlab.timeutils import parse_server_timezone
from marketlab.ui import data_access as da

ATHENS = parse_server_timezone("Europe/Athens")
SIGNAL = pd.Timestamp("2026-12-28 07:45", tz="UTC")
ENTRY = SIGNAL + pd.Timedelta(minutes=15)
NOW = ENTRY + pd.Timedelta(minutes=3)
LIMITS = Limits(3.5, 2.5, 2, 20)
LATER = pd.Timestamp("2026-12-29 12:00", tz="UTC")   # when the journal entries are typed


@pytest.fixture(scope="module")
def models():
    paths = da.Paths(config_dir=DEFAULT_CONFIG_DIR, db_path=Path("x"), data_root=Path("x"), report_dir=Path("x"))
    instrument, costs, max_risk = scanner.trading_models(paths)
    assert costs.slippage_price() == pytest.approx(0.05) and costs.commission_money(1.0) == 0.0
    return instrument, costs, max_risk


def test_server_clock_in_the_config_is_the_one_these_tests_use() -> None:
    assert load_config().sessions.broker_server_timezone.startswith("Europe/Athens")


def _opp(setup="MLH1-2026-12-28-x", direction="long") -> op.Opportunity:
    return op.Opportunity("MLH-1", "0.1", setup, direction, SIGNAL, ENTRY, 2000.20, 1995.31, 2010.31,
                          pd.Timestamp("2026-12-28 16:30", tz="UTC"), "test")


def _ticket(models, o=None, now=NOW) -> prep.Ticket:
    instrument, costs, max_risk = models
    return prep.prepare(o or _opp(), now, [], True, prep.Quote(2000.00, 2000.26, now), 10_000.0, 1.0, max_risk,
                        instrument, costs)


def _record(book: j.Journal, models, opened=pd.Timestamp("2026-12-28 06:00", tz="UTC"), stop=1995.31, lots=0.20,
            direction="long", entry=2000.31, close=None) -> int:
    instrument = models[0]
    target = 2010.31 if direction == "long" else 1990.0
    tid = book.record_open(j.OpenRecord(direction=direction, opened_at=opened, entry_price=entry, lots=lots,
                                        stop=stop, target=target), instrument, NOW)
    if close is not None:
        closed_at, profit = close
        book.record_close(tid, j.CloseRecord(closed_at=closed_at, exit_price=entry, exit_reason="stop loss",
                                             profit=profit, commission=-1.0, swap=0.0), LATER)
    return tid


# --- the account from the journal ----------------------------------------------------------------------------------------


def test_open_trade_risk_hand_calculated(models, tmp_path: Path) -> None:
    instrument, costs, _ = models
    book = j.Journal(tmp_path / "live.sqlite")
    _record(book, models)                                                    # long 0.20 lots, stop 5.00 below
    _record(book, models, direction="short", entry=2000.00, stop=2003.00, lots=0.10)
    positions = ap.open_positions(book.trades(), instrument, costs)
    # Long: (5.00 + 0.05 slippage) x 100 USD per 1.00 per lot x 0.20 = 101.00. Short: 3.05 x 100 x 0.10 = 30.50.
    assert sorted(p.risk for p in positions) == [pytest.approx(30.5), pytest.approx(101.0)]


def test_a_stop_past_the_entry_counts_as_no_price_risk_and_no_stop_as_unknown(models) -> None:
    instrument, costs, _ = models
    trades = pd.DataFrame([
        {"trade_id": 1, "direction": "long", "entry_price": 2000.0, "stop": 2002.0, "lots": 0.20, "closed_at": pd.NaT},
        {"trade_id": 2, "direction": "short", "entry_price": 2000.0, "stop": None, "lots": 0.20, "closed_at": pd.NaT},
        {"trade_id": 3, "direction": "long", "entry_price": 2000.0, "stop": 1990.0, "lots": 0.20,
         "closed_at": pd.Timestamp("2026-12-28 09:00", tz="UTC")},
    ])
    positions = {p.trade_id: p.risk for p in ap.open_positions(trades, instrument, costs)}
    assert positions == {1: pytest.approx(1.0), 2: None}                    # only the 0.05 slippage x 100 x 0.20


def test_closed_trades_count_on_the_brokers_day_not_utc(models, tmp_path: Path) -> None:
    book = j.Journal(tmp_path / "live.sqlite")
    # 21:59 UTC on the 28th is 23:59 in Athens (the 28th); 22:01 UTC is 00:01 on the 29th.
    _record(book, models, close=(pd.Timestamp("2026-12-28 21:59", tz="UTC"), -100.0))
    _record(book, models, close=(pd.Timestamp("2026-12-28 22:01", tz="UTC"), -40.0))
    trades = book.trades()
    day28 = ap.server_day(pd.Timestamp("2026-12-28 12:00", tz="UTC"), ATHENS)
    day29 = ap.server_day(pd.Timestamp("2026-12-28 22:30", tz="UTC"), ATHENS)
    assert str(day28) == "2026-12-28" and str(day29) == "2026-12-29"
    assert ap.realised_on(trades, day28, ATHENS) == pytest.approx(-101.0)  # profit -100 + commission -1
    assert ap.realised_on(trades, day29, ATHENS) == pytest.approx(-41.0)
    assert ap.realised_on(pd.DataFrame(), day28, ATHENS) == 0.0


def test_account_check_combines_open_risk_and_todays_losses(models, tmp_path: Path) -> None:
    instrument, costs, _ = models
    book = j.Journal(tmp_path / "live.sqlite")
    _record(book, models)                                                    # open, risk 101
    _record(book, models, close=(pd.Timestamp("2026-12-28 07:00", tz="UTC"), -150.0))      # -151 today
    t = _ticket(models)
    c = ap.account_check(book.trades(), NOW, ATHENS, 10_000.0, t.loss_at_stop, LIMITS, instrument, costs)
    # Worst case today: 151 + 101 + 101 = 353 > 350.
    assert c.worst_case_today == pytest.approx(353.0) and not c.ok
    assert "today's loss would be 353.00 USD" in c.refusals[0]


# --- decisions -----------------------------------------------------------------------------------------------------------


def _clear_account(models, t: prep.Ticket):
    instrument, costs, _ = models
    return ap.account_check(pd.DataFrame(), NOW, ATHENS, 10_000.0, t.loss_at_stop, LIMITS, instrument, costs)


def test_approval_saves_the_ticket_and_the_decision_together(models, tmp_path: Path) -> None:
    db = tmp_path / "live.sqlite"
    log = ap.DecisionLog(db)
    t = _ticket(models)
    did, pid = log.approve(t, _clear_account(models, t), NOW, note="looks clean")
    saved = prep.PreparationLog(db).entries()
    assert saved["preparation_id"].tolist() == [pid] and saved["lots"].iloc[0] == pytest.approx(0.20)
    d = log.decision_for("MLH-1", t.setup_id)
    assert d["decision"] == "approved" and d["preparation_id"] == pid and d["note"] == "looks clean"
    assert '"worst_case_today": 101.0' in d["account"]
    with pytest.raises(ap.DecisionRefused, match="already approved"):
        log.reject(_opp(), "Other", "changed my mind", NOW)
    with pytest.raises(ap.DecisionRefused, match="already approved"):
        log.approve(t, _clear_account(models, t), NOW)
    assert len(prep.PreparationLog(db).entries()) == 1                     # the refused repeat saved no ticket


def test_approval_is_refused_on_any_ticket_or_account_refusal(models, tmp_path: Path) -> None:
    log = ap.DecisionLog(tmp_path / "live.sqlite")
    late = _ticket(models, now=ENTRY + pd.Timedelta(minutes=20))
    with pytest.raises(ap.DecisionRefused, match="ENTRY PASSED"):
        log.approve(late, _clear_account(models, late), ENTRY + pd.Timedelta(minutes=20))
    t = _ticket(models)
    instrument, costs, _ = models
    full = ap.account_check(pd.DataFrame(), NOW, ATHENS, 10_000.0, t.loss_at_stop, Limits(3.5, 0.5, 2, 20),
                            instrument, costs)
    with pytest.raises(ap.DecisionRefused, match="Open risk would be 101.00"):
        log.approve(t, full, NOW)
    other = ap.account_check(pd.DataFrame(), NOW, ATHENS, 10_000.0, 5.0, LIMITS, instrument, costs)
    with pytest.raises(ap.DecisionRefused, match="different trade size"):
        log.approve(t, other, NOW)
    assert log.entries().empty and prep.PreparationLog(tmp_path / "live.sqlite").entries().empty


def test_rejection_needs_a_reason_and_is_final(models, tmp_path: Path) -> None:
    log = ap.DecisionLog(tmp_path / "live.sqlite")
    with pytest.raises(ap.DecisionRefused, match="Choose a reason"):
        log.reject(_opp(), "because", "", NOW)
    with pytest.raises(ap.DecisionRefused, match="write the reason"):
        log.reject(_opp(), "Other", "  ", NOW)
    log.reject(_opp(), "News or market conditions", "payrolls at 13:30", NOW)
    with pytest.raises(ap.DecisionRefused, match="already rejected"):
        log.approve(_ticket(models), _clear_account(models, _ticket(models)), NOW)
    d = log.decision_for("MLH-1", _opp().setup_id)
    assert (d["decision"], d["reason"], d["preparation_id"], d["account"]) == (
        "rejected", "News or market conditions", None, "{}")


def test_decisions_can_never_be_changed_or_deleted(models, tmp_path: Path) -> None:
    db = tmp_path / "live.sqlite"
    ap.DecisionLog(db).reject(_opp(), "Not available in time", "", NOW)
    conn = sqlite3.connect(db, isolation_level=None)
    for sql in ("UPDATE trade_decisions SET decision='approved'", "DELETE FROM trade_decisions"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO trade_decisions (decided_at, strategy, version, setup_id, direction, decision, note, "
                     "account) VALUES ('x','MLH-1','0.1','other','long','maybe','','{}')")
    conn.close()


def test_ticket_lists_what_cancels_the_setup(models) -> None:
    lines = _ticket(models).invalidated_if()
    assert lines[0].startswith("It is 08:15 London (08:15 UTC) or later")
    assert "The bid reaches the stop (1995.31) before you enter." in lines
    assert any(s.startswith("The bid reaches the take profit (2010.31)") for s in lines)
    short = _ticket(models, o=op.Opportunity("MLH-1", "0.1", "s", "short", SIGNAL, ENTRY, 2000.2, 2005.0, None,
                                             None, "t"))
    assert "The ask reaches the stop (2005.00) before you enter." in short.invalidated_if()
    assert not any("reaches the take profit" in s for s in short.invalidated_if())


def test_decision_summary_counts(models, tmp_path: Path) -> None:
    db = tmp_path / "live.sqlite"
    log = ap.DecisionLog(db)
    t = _ticket(models)
    _, pid = log.approve(t, _clear_account(models, t), NOW)
    log.reject(_opp("b"), "News or market conditions", "", NOW)
    log.reject(_opp("c"), "News or market conditions", "", NOW)
    book = j.Journal(db)
    instrument = models[0]
    book.record_open(j.OpenRecord(direction="long", opened_at=NOW, entry_price=2000.31, lots=0.20, stop=1995.31,
                                  target=2010.31, preparation_id=pid), instrument, NOW)
    _record(book, models)                                                    # a trade with no ticket
    old = prep.PreparationLog(db).save(_ticket(models, o=_opp("old")), NOW)  # a ticket saved before approvals
    book.record_open(j.OpenRecord(direction="long", opened_at=NOW, entry_price=2000.31, lots=0.20, stop=1995.31,
                                  target=2010.31, preparation_id=old), instrument, NOW)
    opportunities = pd.DataFrame({"strategy": ["MLH-1"] * 5, "setup_id": [t.setup_id, "b", "c", "d", "e"],
                                  "checks_passed": [1, 1, 1, 1, 0]})
    s = ap.decision_summary(log.entries(), opportunities, book.trades())
    assert s == {"opportunities": 4, "approved": 1, "rejected": 2, "undecided": 1,
                 "rejected_by_reason": {"News or market conditions": 2}, "approved_recorded": 1,
                 "approved_not_recorded": 0, "trades_without_approval": 2}
    empty = ap.decision_summary(ap.DecisionLog(tmp_path / "e.sqlite").entries(), pd.DataFrame(), pd.DataFrame())
    assert empty["opportunities"] == 0 and empty["approved"] == 0 and empty["trades_without_approval"] == 0


NETWORK = {"socket", "http", "urllib", "requests", "ssl", "smtplib", "ftplib", "asyncio", "subprocess", "MetaTrader5"}


@pytest.mark.parametrize("module", ["marketlab/live/approvals.py", "marketlab/live/preparation.py",
                                    "marketlab/risk/limits.py", "marketlab/live/journal.py"])
def test_approving_cannot_reach_a_broker_or_the_network(module: str) -> None:
    tree = ast.parse(Path(module).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & NETWORK, imported & NETWORK


def test_position_value_and_open_exposure_hand_calculated(models, tmp_path: Path) -> None:
    instrument, costs, _ = models
    # 2,100.00 / 0.01 x 1.00 USD x 0.20 lots = 42,000 USD = 2,100 x 100 oz x 0.20.
    assert ap.position_value(2100.0, 0.20, instrument) == pytest.approx(42_000.0)
    book = j.Journal(tmp_path / "live.sqlite")
    _record(book, models)                                           # long 0.20 at 2000.31: 40,006.20
    c = ap.account_check(book.trades(), NOW, ATHENS, 10_000.0, 101.0, LIMITS, instrument, costs, new_value=40_006.2)
    assert c.exposure == pytest.approx(80_012.4) and c.exposure_multiple == pytest.approx(8.00124)
