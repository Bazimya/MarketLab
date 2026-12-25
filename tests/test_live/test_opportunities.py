"""Trade-opportunity detection: the live-data checks, live-only signals, timing states, no look-ahead, the
append-only record, and the real MLH-2 rules found in live bars."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from marketlab.live import analysis as an
from marketlab.live import opportunities as op
from marketlab.signals import TradeProposal
from marketlab.strategies import mlh2

T0 = pd.Timestamp("2026-12-28 08:00", tz="UTC")


def _combined(n_research: int, n_live: int, start: pd.Timestamp = T0 - pd.Timedelta(hours=10)) -> an.Combined:
    t = pd.date_range(start, periods=n_research + n_live, freq="15min", tz="UTC")
    price = 2000.0 + np.arange(len(t))
    bars = pd.DataFrame({"time_utc": t, "open": price, "high": price + 1, "low": price - 1, "close": price + 0.5,
                         "source": ["research"] * n_research + ["live"] * n_live})
    return an.Combined(bars, t[n_research - 1] if n_research else None, n_live, None, None)


class _Fake:
    """A stand-in strategy that signals at chosen bars and records what it was given."""

    NAME, VERSION = "FAKE", "0.1"
    DEFAULT_PARAMS = {"frozen": True}

    def __init__(self, signal_times, exit_after=pd.Timedelta(hours=6)):
        self.signal_times = [pd.Timestamp(s) for s in signal_times]
        self.exit_after = exit_after
        self.seen_last_bar = None
        self.seen_params = None

    def generate(self, bars, params):
        self.seen_last_bar, self.seen_params = bars["time_utc"].max(), params
        return [TradeProposal(signal_time=s, direction="long", stop_price=1990.0, take_profit_price=2100.0,
                              setup_id=f"FAKE-{s:%H%M}", explanation="fake", exit_at=s + self.exit_after)
                for s in self.signal_times if s <= bars["time_utc"].max()]


# --- may live data be used? --------------------------------------------------------------------------------------------


def test_all_three_data_checks_must_pass() -> None:
    ok = _combined(4, 4)
    assert op.data_checks(True, "fresh", "PASS", ok) == []
    assert "not live" in op.data_checks(False, "last update 5 min ago", "PASS", ok)[0]
    assert "agreement check fails" in op.data_checks(True, "", "FAIL", ok)[0]
    assert "can't be compared" in op.data_checks(True, "", None, ok)[0]
    gap = an.Combined(ok.bars, ok.research_end, 4, T0, T0 + pd.Timedelta(hours=1))
    assert "missing between" in op.data_checks(True, "", "PASS", gap)[0]
    assert len(op.data_checks(False, "x", "FAIL", gap)) == 3


def test_standing_prefers_the_final_holdout_and_only_pass_is_supported() -> None:
    assert op.standing("PASS", "INCONCLUSIVE") == op.Standing("INCONCLUSIVE", "final holdout evaluation")
    assert op.standing("FAIL", None) == op.Standing("FAIL", "validation")
    assert op.standing(None, None).verdict is None
    assert op.standing("PASS", None).supported and not op.standing("PASS", "INCONCLUSIVE").supported
    assert not op.standing("INCONCLUSIVE", None).supported


@pytest.mark.parametrize("oos, warned", [("FAIL", True), ("PASS", False), ("INCONCLUSIVE", False),
                                         ("INVALID", False), (None, False)])
def test_only_a_failed_out_of_sample_check_adds_a_warning(oos, warned) -> None:
    s = op.standing("PASS", "INCONCLUSIVE", oos, "2020-2022 out-of-sample check")
    assert (s.verdict, s.source, s.supported) == ("INCONCLUSIVE", "final holdout evaluation", False)   # unchanged
    assert (s.warning is not None) == warned
    if warned:
        assert "FAILED the 2020-2022 out-of-sample check" in s.warning
        assert s.record_source == "final holdout evaluation; out-of-sample check FAIL (2020-2022 out-of-sample check)"
    else:
        assert s.record_source == "final holdout evaluation"


def test_the_warning_never_makes_a_pass_unsupported_or_a_fail_supported() -> None:
    assert op.standing("PASS", None, "FAIL", "x").supported           # a warning, not a new verdict
    assert not op.standing("FAIL", None, "PASS", "x").supported
    assert op.standing(None, None, "FAIL", "x").warning is not None   # shown even when never validated


# --- detection ------------------------------------------------------------------------------------------------------------


def test_only_signals_on_live_bars_are_opportunities() -> None:
    combined = _combined(40, 8)                                     # live bars start at T0
    research_bar, live_bar = T0 - pd.Timedelta(minutes=30), T0 + pd.Timedelta(minutes=30)
    fake = _Fake([research_bar, live_bar])
    found = op.detect(combined, {"FAKE": fake}, now=T0 + pd.Timedelta(hours=2))
    assert [o.signal_time for o in found] == [live_bar]
    o = found[0]
    assert o.entry_time == live_bar + pd.Timedelta(minutes=15)
    assert o.signal_close == float(combined.bars.set_index("time_utc").loc[live_bar, "close"])
    assert o.risk == pytest.approx(o.signal_close - 1990.0)
    assert o.reward_risk == pytest.approx((2100.0 - o.signal_close) / o.risk)
    assert fake.seen_params == {"frozen": True}                     # frozen defaults, never other values


def test_no_bar_ending_after_now_is_given_to_a_strategy() -> None:
    combined = _combined(40, 8)
    fake = _Fake([])
    now = T0 + pd.Timedelta(minutes=50)                              # the 08:45 bar is still forming
    op.detect(combined, {"FAKE": fake}, now=now)
    assert fake.seen_last_bar == T0 + pd.Timedelta(minutes=30)       # 08:30 bar ended at 08:45 <= now
    late = _Fake([T0 + pd.Timedelta(minutes=45)])
    assert op.detect(combined, {"FAKE": late}, now=now) == []        # signal on the forming bar: not yet known


def test_old_signals_are_not_shown() -> None:
    combined = _combined(4, 200)
    old, fresh = T0 + pd.Timedelta(hours=1), T0 + pd.Timedelta(hours=40)
    found = op.detect(combined, {"FAKE": _Fake([old, fresh])}, now=T0 + pd.Timedelta(hours=48))
    assert [o.signal_time for o in found] == [fresh]


def test_states_at_their_exact_boundaries() -> None:
    combined = _combined(4, 80)
    sig = T0 + pd.Timedelta(hours=1)
    o = op.detect(combined, {"FAKE": _Fake([sig], exit_after=pd.Timedelta(hours=2))}, now=T0 + pd.Timedelta(hours=9))[0]
    entry = sig + pd.Timedelta(minutes=15)
    assert o.state(entry) == op.ENTRY_NOW
    assert o.state(entry + pd.Timedelta(minutes=14, seconds=59)) == op.ENTRY_NOW
    assert o.state(entry + pd.Timedelta(minutes=15)) == op.ENTRY_PASSED
    assert o.state(sig + pd.Timedelta(hours=2) - pd.Timedelta(seconds=1)) == op.ENTRY_PASSED
    assert o.state(sig + pd.Timedelta(hours=2)) == op.ENDED


# --- the record ----------------------------------------------------------------------------------------------------------------


def test_record_keeps_the_first_sighting_and_cannot_be_changed(tmp_path: Path) -> None:
    combined = _combined(4, 80)
    sig = T0 + pd.Timedelta(hours=1)
    log = op.OpportunityLog(tmp_path / "live.sqlite")
    standings = {"FAKE": op.Standing("FAIL", "validation")}
    first_seen = sig + pd.Timedelta(minutes=16)
    found = op.detect(combined, {"FAKE": _Fake([sig])}, now=first_seen)
    assert log.record(found, standings, ["The MT5 feed is not live: x"], first_seen) == 1
    assert log.record(found, standings, [], first_seen + pd.Timedelta(minutes=1)) == 0     # same one again
    rows = log.entries()
    assert len(rows) == 1
    r = rows.iloc[0]
    assert r["detected_at"] == first_seen and r["checks_passed"] == 0 and "not live" in r["check_notes"]
    assert (r["research_verdict"], r["research_source"]) == ("FAIL", "validation")
    # The warning shown is kept with the record.
    warned = {"FAKE": op.Standing("INCONCLUSIVE", "final holdout evaluation", "FAIL", "2020-2022 check")}
    later = op.detect(combined, {"FAKE": _Fake([sig + pd.Timedelta(hours=1)])}, now=first_seen + pd.Timedelta(hours=1))
    assert log.record(later, warned, [], first_seen + pd.Timedelta(hours=1)) == 1
    assert log.entries()["research_source"].tolist()[0] == \
        "final holdout evaluation; out-of-sample check FAIL (2020-2022 check)"
    conn = sqlite3.connect(tmp_path / "live.sqlite", isolation_level=None)
    for sql in ("UPDATE opportunities SET stop = 0", "DELETE FROM opportunities"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute(sql)
    conn.close()


def test_scan_records_every_opportunity_even_when_checks_fail(tmp_path: Path) -> None:
    combined = _combined(4, 80)
    log = op.OpportunityLog(tmp_path / "live.sqlite")
    now = T0 + pd.Timedelta(hours=3)
    result = op.scan(combined, {"FAKE": _Fake([T0 + pd.Timedelta(hours=1)])}, {}, False, "stale", "PASS", now, log)
    assert not result.usable and result.new_records == 1 and len(result.opportunities) == 1
    assert result.summary()["opportunities"][0]["state"] == op.ENTRY_PASSED


# --- the real MLH-2 rules on live bars --------------------------------------------------------------------------------------


def _uptrend_week_days(days: int, live_from: pd.Timestamp) -> an.Combined:
    """M15 bars, weekdays only, rising 1 USD a bar, so the 20-day trend is up and MLH-2 buys each morning."""
    t = pd.date_range("2026-11-02 00:00", "2026-12-29 23:45", freq="15min", tz="UTC")
    t = t[t.day_of_week < 5]
    price = 2000.0 + np.arange(len(t)) * 0.25
    bars = pd.DataFrame({"time_utc": t, "open": price, "high": price + 1.0, "low": price - 1.0, "close": price + 0.1})
    bars["source"] = np.where(bars["time_utc"] >= live_from, "live", "research")
    return an.Combined(bars, bars.loc[bars["source"] == "research", "time_utc"].max(),
                       int((bars["source"] == "live").sum()), None, None)


def test_real_mlh2_signal_is_found_in_live_bars_and_unchanged_by_later_bars() -> None:
    live_from = pd.Timestamp("2026-12-29 00:00", tz="UTC")
    combined = _uptrend_week_days(40, live_from)
    signal_bar = pd.Timestamp("2026-12-29 07:45", tz="UTC")          # ends 08:00 London (UTC in winter)
    now = signal_bar + pd.Timedelta(minutes=20)
    found = op.detect(combined, {"MLH-2": mlh2}, now=now)
    assert [(o.strategy, o.direction, o.signal_time) for o in found] == [("MLH-2", "long", signal_bar)]
    o = found[0]
    assert o.state(now) == op.ENTRY_NOW and o.target is None
    assert o.stop < o.signal_close and o.exit_at == pd.Timestamp("2026-12-29 16:30", tz="UTC")
    # History cut off at that moment gives the identical result: the later bars change nothing (no look-ahead).
    cut = combined.bars[combined.bars["time_utc"] + pd.Timedelta(minutes=15) <= now]
    assert op.detect(an.Combined(cut, combined.research_end, 0, None, None), {"MLH-2": mlh2}, now=now) == found
    # The previous day's MLH-2 signal came from research bars, so it is not offered.
    assert all(o.signal_time >= live_from for o in op.detect(combined, {"MLH-2": mlh2},
                                                              now=now, recent=pd.Timedelta(days=5)))


def test_experimental_versions_are_never_scanned() -> None:
    from marketlab.strategies import APPROVED_STRATEGIES

    assert set(APPROVED_STRATEGIES) == {"MLH-1", "MLH-2", "MLH-3"}
    assert all("-x" not in str(m.VERSION) for m in APPROVED_STRATEGIES.values())


# --- standings from the experiment records ------------------------------------------------------------------------------------


def _record(eid, strategy, notes, verdict, created, metrics=None, status="completed"):
    return {"experiment_id": eid, "strategy_name": strategy, "strategy_version": "0.1", "notes": notes,
            "verdict": verdict, "status": status, "created_at": created, "dataset_id": "d",
            "date_range_start": "2020-05-04", "date_range_end": "2022-09-18", "metrics": metrics or {}}


def test_standings_carry_the_latest_completed_out_of_sample_verdict(monkeypatch) -> None:
    from marketlab.live import scanner

    records = [
        _record("v2", "MLH-2", "M5 validation summary", "PASS", "2026-12-23T10:00:00"),
        _record("h2", "MLH-2", "M5 FINAL HOLDOUT evaluation (holdout event 1)", "INCONCLUSIVE", "2026-12-23T11:00:00"),
        _record("o2", "MLH-2", "Out-of-sample check summary '2020-2022 out-of-sample check'", "FAIL",
                "2026-12-24T18:53:00", {"check": "2020-2022 out-of-sample check"}),
        _record("o1", "MLH-1", "Out-of-sample check summary 'x'", "FAIL", "2026-12-24T18:50:00", {"check": "x"}),
        _record("o1b", "MLH-1", "Out-of-sample check summary 'x'", None, "2026-12-24T18:52:00", status="failed"),
        _record("o3", "MLH-3", "Out-of-sample check summary 'y'", "PASS", "2026-12-24T18:54:00", {"check": "y"}),
    ]
    monkeypatch.setattr(scanner.da, "list_experiments", lambda paths: records)
    got = scanner.standings(None)
    assert (got["MLH-2"].verdict, got["MLH-2"].out_of_sample) == ("INCONCLUSIVE", "FAIL")
    assert "2020-2022 out-of-sample check" in got["MLH-2"].warning
    assert got["MLH-1"].out_of_sample == "FAIL"     # a later run that crashed is not a verdict and hides nothing
    assert got["MLH-3"].out_of_sample == "PASS" and got["MLH-3"].warning is None
