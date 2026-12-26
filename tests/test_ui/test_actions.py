"""Dashboard buttons: they call the same engine code as the command line, keep raw data immutable,
never touch the final holdout, and are switched off where MARKETLAB_UI_ACTIONS=off."""

from __future__ import annotations

import stat

import pandas as pd
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from marketlab.research import catalog, insights
from marketlab.ui import actions
from marketlab.ui import auth
from marketlab.ui import data_access as da
from tests.test_research.test_validate_command import _write_mt5_export
from tests.test_ui.test_dashboard import APP, PASSWORD, _app, _sign_in


@pytest.mark.parametrize("name, expected", [
    ("XAUUSD_M15_202401020000_202412312345.csv", "XAUUSD_M15_202401020000_202412312345.csv"),
    ("../../etc/passwd.csv", "passwd.csv"),
    ("C:\\Users\\me\\gold export (1).CSV", "gold_export_1.csv"),
    (".hidden.txt", "hidden.txt"),
    ("noextension", "noextension"),                                    # MT5 can write exports with no extension
    ("XAUUSD.m_M15_202209200100_202612232045", "XAUUSD.m_M15_202209200100_202612232045"),
])
def test_safe_file_name(name: str, expected: str) -> None:
    assert actions.safe_file_name(name) == expected


@pytest.mark.parametrize("name", ["data.xlsx", "script.py", "page.html"])
def test_only_csv_or_txt_accepted(name: str) -> None:
    with pytest.raises(ValueError):
        actions.safe_file_name(name)


@pytest.mark.parametrize("name, tf", [("XAUUSD_M15_2024.csv", "M15"), ("XAUUSD_H1_x.csv", "H1"),
                                      ("XAUUSD_M1_x.csv", "M1"), ("gold.csv", None), ("XAUUSD_M150.csv", None)])
def test_guess_timeframe(name: str, tf) -> None:
    assert actions.guess_timeframe(name) == tf


def _paths(tmp_path: Path, config_dir: Path) -> da.Paths:
    return da.Paths(config_dir=config_dir, db_path=tmp_path / "db.sqlite", data_root=tmp_path / "data",
                    report_dir=tmp_path / "reports")


def test_upload_is_stored_read_only_and_never_replaced(tmp_path: Path, ready_config_dir: Path) -> None:
    paths = _paths(tmp_path, ready_config_dir)
    first = actions.add_uploaded_file("XAUUSD_M15.csv", b"<DATE>\t<TIME>\n2024.01.02\t00:00:00\n", paths)
    assert not first.already_present and first.raw_path.parent == tmp_path / "data" / "raw" / "XAUUSD"
    assert not first.raw_path.stat().st_mode & stat.S_IWUSR                          # read-only
    again = actions.add_uploaded_file("XAUUSD_M15.csv", b"<DATE>\t<TIME>\n2024.01.02\t00:00:00\n", paths)
    assert again.already_present
    with pytest.raises(Exception, match="never replaced"):
        actions.add_uploaded_file("XAUUSD_M15.csv", b"different content\n", paths)
    assert first.raw_path.read_bytes() == b"<DATE>\t<TIME>\n2024.01.02\t00:00:00\n"
    with pytest.raises(ValueError, match="empty"):
        actions.add_uploaded_file("empty.csv", b"", paths)


def _ready_dataset(tmp_path: Path, config_dir: Path) -> tuple[da.Paths, str]:
    paths = _paths(tmp_path, config_dir)
    _write_mt5_export(tmp_path / "export.csv", "15min", "2024-01-01", "2024-12-31 23:45")
    added = actions.add_uploaded_file("XAUUSD_M15_2024.csv", (tmp_path / "export.csv").read_bytes(), paths)
    report = actions.check_file(added.raw_path, "M15", paths)
    assert report.row_count > 0
    return paths, actions.prepare_dataset(added.raw_path, "M15", paths).dataset_id


def test_run_button_records_a_validation_and_opens_it(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    at.sidebar.radio[0].set_value("Validation").run()
    assert not at.exception and at.selectbox[0].value["name"] == "MLH-3"      # newest strategy by default
    at.selectbox[0].set_value(at.selectbox[0].options[0]).run()                # options are labels in AppTest
    assert at.selectbox[1].value == dataset_id
    at.checkbox[0].uncheck().run()                      # no parameter sensitivity: faster test
    next(b for b in at.button if b.label == "Run the validation").click().run()
    assert not at.exception, at.exception
    assert any("Verdict:" in m.value for m in at.markdown)

    summaries = [e for e in da.list_experiments(paths) if e.get("verdict")]
    assert len(summaries) == 1 and summaries[0]["dataset_id"] == dataset_id
    assert da.holdout_events(paths).empty                # the final holdout was never opened

    next(b for b in at.button if b.label == "See the full result").click().run()
    assert at.sidebar.radio[0].value == "Results" and at.selectbox[0].value == summaries[0]["experiment_id"]
    assert not at.exception and any("verdict: " in m.value for m in at.markdown)


def test_backtest_wizard_runs_with_chosen_settings_and_opens_results(monkeypatch, tmp_path: Path,
                                                                     ready_config_dir: Path) -> None:
    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    at.sidebar.radio[0].set_value("Backtest").run()
    assert not at.exception and at.selectbox(key="bt_dataset").value == dataset_id
    at.number_input(key="bt_risk").set_value(0.0).run()                        # invalid: run is disabled
    assert any("Fix these before running" in w.value for w in at.warning)
    assert at.button(key="bt_run").disabled
    at.number_input(key="bt_risk").set_value(0.5).run()
    at.number_input(key="bt_capital").set_value(20000.0).run()
    at.text_input(key="bt_name").input("half risk").run()
    assert not at.button(key="bt_run").disabled
    at.button(key="bt_run").click().run()
    assert not at.exception, at.exception
    [record] = da.list_experiments(paths)
    assert record["notes"] == 'Backtest "half risk"' and record["verdict"] is None
    settings = record["metrics"]["data_info"]["backtest_settings"]
    assert settings["risk_per_trade_percent"] == 0.5 and settings["starting_balance"] == 20000.0
    assert settings["evaluated_window"] == "2024-07-01..2024-09-30"            # the validation period preset
    at.button(key="bt_results").click().run()
    assert at.sidebar.radio[0].value == "Results" and at.selectbox[0].value == record["experiment_id"]
    assert not at.exception


def test_pages_block_until_settings_are_ready(monkeypatch, tmp_path: Path, unready_config_dir: Path) -> None:
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       unready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Validation").run()
    assert not at.exception and any("can't run until" in w.value for w in at.warning)
    assert not any(b.label == "Run the validation" for b in at.button)
    next(b for b in at.button if b.label == "Go to settings").click().run()
    assert at.sidebar.radio[0].value == "Settings"


def test_import_page_lists_history_and_waits_for_a_file(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    _ready_dataset(tmp_path, ready_config_dir)
    from marketlab.data.importer import append_history

    append_history(tmp_path / "data", {"at": "2026-12-24T09:00:00+00:00", "file_name": "x.csv", "status": "failed",
                                       "message": "the file is empty"})
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Import data").run()
    assert not at.exception and len(at.get("file_uploader")) == 1
    assert at.dataframe[0].value["Result"].tolist() == ["failed"]


def test_actions_switched_off(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    _ready_dataset(tmp_path, ready_config_dir)
    monkeypatch.setenv("MARKETLAB_UI_ACTIONS", "off")
    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    for page in ("Import data", "Backtest", "Validation"):
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception and "switched off" in at.info[0].value
        assert not any(b.label in {"Run the validation", "Run the backtest", "Import this file"} for b in at.button)
    assert len(at.get("file_uploader")) == 0


def test_strategy_versions_page_create_test_compare_decide(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    original = actions.run_test(dataset_id, paths, strategy_name="MLH-2", parameter_sensitivity=False)
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Strategy versions").run()
    assert not at.exception and any("No experimental versions yet" in m.value for m in at.markdown)

    at.selectbox(key="ver_new_base").set_value("MLH-2").run()
    assert at.button(key="ver_new_create").disabled                     # nothing chosen to skip yet
    at.multiselect(key="ver_new_values").select("With a strong trend").run()
    at.text_area(key="ver_new_reason").input("strong-trend trades leaned negative in development").run()
    at.button(key="ver_new_create").click().run()
    assert not at.exception, at.exception
    [view] = da.list_strategy_versions(paths)
    assert view.record["version_id"] == "MLH-2 v0.1-x1" and view.status == "proposed"
    assert view.record["change"] == {"feature": "trend_alignment", "conditions": ["With a strong trend"]}
    assert not any(r.key == "ver_dec_MLH-2_v0_1-x1" for r in at.radio)  # no decision before a test

    at.button(key="ver_run_MLH-2_v0_1-x1").click().run()
    assert not at.exception, at.exception
    assert any("Experimental verdict:" in m.value for m in at.markdown)
    assert da.holdout_events(paths).empty
    at.button(key="ver_refresh_MLH-2_v0_1-x1").click().run()
    assert not at.exception, at.exception
    [view] = da.list_strategy_versions(paths)
    assert view.status == "validated" and len(view.validations) == 1
    table = at.dataframe[0].value
    assert {"Original", "Experimental", "Difference"} <= set(table.columns)
    trades = table[(table["Measure"] == "Trades") & table["Period"].str.startswith("Validation period (out")]
    assert trades["Original"].iloc[0] == str(original.outcome.summary["headline"]["trades"])
    assert any("has now judged 2 versions" in m.value for m in at.markdown)   # the period's reuse is shown

    at.radio(key="ver_dec_MLH-2_v0_1-x1").set_value("approved").run()
    at.button(key="ver_decide_MLH-2_v0_1-x1").click().run()              # no note: refused, nothing recorded
    assert da.list_strategy_versions(paths)[0].status == "validated"
    at.text_input(key="ver_note_MLH-2_v0_1-x1").input("test approval").run()
    at.button(key="ver_decide_MLH-2_v0_1-x1").click().run()
    assert not at.exception, at.exception
    assert da.list_strategy_versions(paths)[0].status == "approved"

    at.sidebar.radio[0].set_value("Strategies").run()
    assert not at.exception and any("Experimental versions:" in m.value for m in at.markdown)

    monkeypatch.setenv("MARKETLAB_UI_ACTIONS", "off")
    at.sidebar.radio[0].set_value("Strategy versions").run()
    assert not at.exception
    assert not any(b.key and b.key.startswith(("ver_run", "ver_new", "ver_decide")) for b in at.button)


def test_improvement_ideas_page_turns_an_idea_into_a_version_and_tracks_it(monkeypatch, tmp_path: Path,
                                                                           ready_config_dir: Path) -> None:
    from marketlab.research import proposals as pr

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    actions.run_test(dataset_id, paths, strategy_name="MLH-2", parameter_sensitivity=False)
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Improvement ideas").run()            # the real idea finder, on real records
    assert not at.exception, at.exception

    def planted(feature, condition):
        change = {"feature": feature, "conditions": [condition]}
        return pr.Idea(pr.proposal_key("MLH-2", "0.1", "skip_condition", change), "MLH-2", "0.1", "skip_condition",
                       change, f"MLH-2 without “{condition}” trades", "planted for the test", pr.EXPLORATORY,
                       "Market conditions", {"source": "test"}, {"trades": 100, "mean_r": 0.0},
                       {"trades": 60, "mean_r": 0.1})

    ideas = [planted("weekday", "Monday"), planted("weekday", "Friday")]
    monkeypatch.setattr(pr, "condition_ideas", lambda *a, **k: list(ideas))
    monkeypatch.setattr(pr, "parameter_ideas", lambda *a, **k: [])
    at.run()
    assert not at.exception, at.exception
    monday, friday = (f"idea_{i.key}" for i in ideas)
    assert any("Success rule, fixed now" in m.value for m in at.markdown)

    at.button(key=f"{monday}_create").click().run()
    assert not at.exception, at.exception
    [view] = da.list_strategy_versions(paths)
    assert view.record["change"] == {"feature": "weekday", "conditions": ["Monday"]}
    assert view.record["evidence"]["prediction"].startswith("Holds up only if")
    at.run()
    assert not any(b.key == f"{monday}_create" for b in at.button)       # an idea is recorded only once

    at.button(key=f"{friday}_dismiss").click().run()                      # no note: refused
    assert da.list_proposal_events(paths) == []
    at.text_input(key=f"{friday}_note").input("weekday effects are usually noise").run()
    at.button(key=f"{friday}_dismiss").click().run()
    assert not at.exception and [e["event"] for e in da.list_proposal_events(paths)] == ["dismissed"]
    assert not any(b.key == f"{friday}_create" for b in at.button)
    at.button(key=f"{friday}_reopen").click().run()
    assert [e["event"] for e in da.list_proposal_events(paths)] == ["dismissed", "reopened"]

    job = actions.run_test(dataset_id, paths, strategy_name="MLH-2", parameter_sensitivity=False,
                           version_id=view.record["version_id"])
    at.run()
    assert not at.exception, at.exception
    track = at.dataframe[0].value
    assert track["Version"].tolist() == ["MLH-2 v0.1-x1"]
    groups = catalog.group_experiments(da.list_experiments(paths))
    expected = pr.held_up(insights.latest_validation(groups, "MLH-2 v0.1"),
                          insights.latest_validation(groups, "MLH-2 v0.1-x1"), 30)[0]
    assert job.outcome.summary_experiment_id and track["Held up?"].iloc[0] == {True: "Yes", False: "No"}[expected]


def test_live_market_page_key_status_and_agreement(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.live import key as feed_key
    from marketlab.live.feed import LiveStore
    from marketlab.research.datasets import load_research_dataset
    from marketlab.timeutils import parse_server_timezone

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Live market").run()
    assert not at.exception, at.exception
    assert any("Market: NO FEED" in m.value for m in at.markdown)
    assert not (live_dir / "live.sqlite").exists()                      # the page never creates the database

    at.button(key="live_new_key").click().run()
    assert not at.exception
    [shown] = [x.value for x in at.code]
    assert feed_key.check_key(live_dir, shown)
    at.run()
    assert not at.code                                                   # shown once only
    assert any("can't be shown again" in m.value for m in at.markdown)

    # Deliveries copied from the imported bars (the test broker clock is UTC, so server time = UTC).
    bars = load_research_dataset(dataset_id, paths.data_root).bars.iloc[-40:]
    def message(frame, bump=0.0, bid=2000.0):
        rows = [[int(t.value // 10**9), o, h + bump, l, c, 10, 20]
                for t, o, h, l, c in zip(frame["time_utc"], frame["open"], frame["high"], frame["low"], frame["close"])]
        return {"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "bars": rows,
                "quote": {"bid": bid, "ask": bid + 0.2, "server_time": int(datetime.now(timezone.utc).timestamp()) - 5}}
    store = LiveStore(live_dir / "live.sqlite")
    clock = parse_server_timezone("Etc/UTC")
    store.accept_message(message(bars.iloc[0:0], bid=1999.5), clock)           # an earlier quote: the price has moved
    assert store.accept_message(message(bars.iloc[:30]), clock).stored == 30
    at.run()
    assert not at.exception, at.exception
    assert any("Market: LIVE" in m.value for m in at.markdown)
    assert any("Agreement check: PASS" in m.value and "30 of 30" in m.value for m in at.markdown)
    text = " ".join(m.value for m in at.markdown)
    assert "MT5 terminals sending" in text and "unnamed (script before 1.10)" in text
    assert "1 · Market prices" in text and "2 · Market analysis" in text and "3 · Trade proposals" in text
    assert any(b.key == "live_step_2" for b in at.button)
    assert "older than 1.10" in text                                             # the test messages carry no version

    store.accept_message(message(bars.iloc[30:32], bump=1.0), clock)        # two bars that differ from the data
    at.run()
    assert any("Agreement check: FAIL" in m.value and "30 of 32" in m.value for m in at.markdown)


def test_market_analysis_page_not_live_then_live(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.live.feed import LiveStore
    from marketlab.timeutils import parse_server_timezone

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    actions.run_test(dataset_id, paths, strategy_name="MLH-2", parameter_sensitivity=False)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Market analysis").run()
    assert not at.exception, at.exception
    assert any("Market: NO FEED" in m.value for m in at.markdown)
    assert any("as of 01 Jan 2025 00:00 UTC" in m.value for m in at.markdown)
    frames = [d.value for d in at.dataframe]
    timeframes = next(f for f in frames if "Timeframe" in f.columns)
    assert list(timeframes["Timeframe"]) == ["15 minutes", "1 hour", "4 hours", "Daily"]
    assert any("Market condition:" in h.value for h in at.subheader)
    assert any("Economic calendar" in h.value for h in at.subheader)
    assert any("Not received yet" in m.value for m in at.markdown)              # no feed, no calendar
    table = next(f for f in frames if "Past trades" in f.columns)
    assert set(table["Strategy"]) == {"MLH-2"} and len(table) == 5
    assert table["Past trades"].sum() > 0

    # Live bars continuing after a gap (the test broker clock is UTC, so server time = UTC).
    now = datetime.now(timezone.utc)
    start = pd.Timestamp(now).floor("15min") - pd.Timedelta(hours=2)
    rows = [[int((start + pd.Timedelta(minutes=15 * i)).value // 10**9), 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]
            for i in range(4)]
    soon = int(now.timestamp()) + 3 * 3600
    event = {"id": 7, "event": 840030016, "time": soon, "mode": "CALENDAR_TIMEMODE_DATETIME",
             "importance": "CALENDAR_IMPORTANCE_HIGH", "currency": "USD", "name": "Nonfarm Payrolls",
             "actual": None, "forecast": 165.0, "previous": 150.0, "revision": 0}
    for bid, sent in ((2100.1, []), (2100.4, rows)):                           # the price moved between messages
        LiveStore(live_dir / "live.sqlite").accept_message(
            {"version": 1, "script_version": "1.10", "source": "mac", "symbol": "XAUUSD.m", "timeframe": "M15",
             "bars": sent, "calendar": [event],
             "quote": {"bid": bid, "ask": bid + 0.2, "server_time": int(now.timestamp()) - 5}},
            parse_server_timezone("Etc/UTC"))
    at.run()
    assert not at.exception, at.exception
    assert any("Market: LIVE" in m.value for m in at.markdown)
    cal = next(d.value for d in at.dataframe if "Event" in d.value.columns)
    assert list(cal["Event"]) == ["Nonfarm Payrolls"] and list(cal["Forecast"]) == ["165"]
    assert any("no bars, not filled in" in m.value for m in at.markdown)        # 2025 to now: reported gap
    assert any(">4<" in m.value or "4</span>" in m.value for m in at.markdown)   # 4 live bars added


def test_trade_opportunities_page_needs_live_data_and_names_failed_checks(monkeypatch, tmp_path: Path,
                                                                          ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.live.feed import LiveStore
    from marketlab.timeutils import parse_server_timezone

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    actions.run_test(dataset_id, paths, strategy_name="MLH-2", parameter_sensitivity=False)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Trade opportunities").run()
    assert not at.exception, at.exception
    assert any("Nothing to scan yet" in m.value for m in at.markdown)

    # Fresh live bars, but long after the imported history ends (2025): the hole must block live use.
    now = datetime.now(timezone.utc)
    start = pd.Timestamp(now).floor("15min") - pd.Timedelta(hours=2)
    rows = [[int((start + pd.Timedelta(minutes=15 * i)).value // 10**9), 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]
            for i in range(4)]
    LiveStore(live_dir / "live.sqlite").accept_message(
        {"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "bars": rows,
         "quote": {"bid": 2100.4, "ask": 2100.6, "server_time": int(now.timestamp()) - 5}},
        parse_server_timezone("Etc/UTC"))
    at.run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Live data checks: FAIL" in text and "missing between the imported history" in text
    assert "can&#x27;t be compared" in text or "can't be compared" in text           # no shared bars with the history
    assert "Research support" in text and "MLH-2" in text                              # no strategy has passed
    assert "nothing below is an opportunity" in text


def test_prepare_a_trade_shows_the_mt5_ticket_and_saves_it(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.live import opportunities as op
    from marketlab.live import scanner
    from marketlab.live.feed import LiveStore
    from marketlab.timeutils import parse_server_timezone

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    now = datetime.now(timezone.utc)
    bar = int((pd.Timestamp(now).floor("15min") - pd.Timedelta(minutes=15)).value // 10**9)
    LiveStore(live_dir / "live.sqlite").accept_message(
        {"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "bars": [[bar, 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]],
         "quote": {"bid": 2100.4, "ask": 2100.6, "server_time": int(now.timestamp()) - 2}},
        parse_server_timezone("Etc/UTC"))
    # A buy whose entry window is open now (the scan itself is tested in tests/test_live/test_opportunities.py).
    t_now = pd.Timestamp(now)
    opp = op.Opportunity("MLH-1", "0.1", "MLH1-test-long", "long", t_now - pd.Timedelta(minutes=18),
                         t_now - pd.Timedelta(minutes=3), 2100.2, 2095.0, 2110.0, t_now + pd.Timedelta(hours=5), "test")
    monkeypatch.setattr(scanner, "run", lambda paths, now=None, record=True: op.Scan(t_now, [], [opp], 0))
    monkeypatch.setattr(scanner, "standings", lambda paths: {"MLH-1": op.standing(
        "FAIL", None, "FAIL", "2020-2022 out-of-sample check")})

    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Trade opportunities").run()
    assert not at.exception, at.exception
    assert any("Enter your account balance" in m.value for m in at.markdown)        # no balance yet: preview only
    warnings = [w.value for w in at.warning]
    assert len(warnings) == 2 and all("FAILED the 2020-2022 out-of-sample check" in w for w in warnings)  # card + ticket
    assert any("Failed out-of-sample check" in m.value for m in at.markdown)        # badge on the card
    assert any(e.label == "The market at the signal" for e in at.expander)        # context as of the signal bar
    assert any("Market condition at the signal:" in m.value for m in at.markdown)
    assert any("In plain words:" in m.value and "MLH-1" in m.value and "rules say buy gold now, with a stop loss at "
               "2095.00 (5.20 USD per ounce from the signal close), take profit at 2110.00" in m.value
               and "not a recommendation" in m.value for m in at.markdown)
    save = next(b for b in at.button if b.key == "prep_approve")
    assert save.disabled

    next(n for n in at.number_input if n.key == "prep_balance").set_value(10_000.0).run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    # Buy at ask 2100.60 + 0.05 = 2100.65; stop 2095.00 is 5.65 away = 565 USD/lot; 100 USD budget -> 0.17 lots.
    assert "Ticket: PASS" in text and "0.17 lots" in text
    assert "Volume: 0.17" in text and "Stop Loss: 2095.00" in text and "Take Profit: 2110.00" in text
    # At the stop: (5.65 + 0.05) x 100 x 0.17 = 96.90, plus the test config's commission 7.00/lot x 0.17 = 1.19.
    assert "−98.09 USD" in text
    assert "157.76 USD" in text                                   # (2110.00 - 2100.65) x 100 x 0.17 - 1.19
    assert "Account limits: PASS" in text and "0 of 2" in text
    assert "This setup is cancelled if" in text and "The bid reaches the stop (2095.00) before you enter." in text

    next(n for n in at.number_input if n.key == "prep_risk").set_value(0.0).run()
    assert any("above 0%" in m.value for m in at.markdown)
    assert next(b for b in at.button if b.key == "prep_approve").disabled
    next(n for n in at.number_input if n.key == "prep_risk").set_value(1.0).run()

    next(t for t in at.text_input if t.key == "decision_note").set_value("clean break").run()
    next(b for b in at.button if b.key == "prep_approve").click().run()
    assert not at.exception, at.exception
    assert any("Approved: decision 1, ticket 1" in s.value and "Nothing was sent" in s.value for s in at.success)
    assert at.dataframe[-1].value["Lots"].tolist() == [0.17]                     # the ticket the approval saved
    decided = at.dataframe[-2].value
    assert decided["Decision"].tolist() == ["approved"] and decided["Note"].tolist() == ["clean break"]
    at.run()
    assert not at.exception, at.exception
    assert not any(b.key in ("prep_approve", "prep_reject") for b in at.button)  # the first decision is final
    assert any("Approved at" in s.value and "place the order yourself" in s.value for s in at.success)


def test_rejecting_an_opportunity_is_recorded_with_its_reason_and_limits_block_approval(
        monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.live import opportunities as op
    from marketlab.live import scanner
    from marketlab.live.feed import LiveStore
    from marketlab.timeutils import parse_server_timezone

    paths, dataset_id = _ready_dataset(tmp_path, ready_config_dir)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    now = datetime.now(timezone.utc)
    bar = int((pd.Timestamp(now).floor("15min") - pd.Timedelta(minutes=15)).value // 10**9)
    LiveStore(live_dir / "live.sqlite").accept_message(
        {"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "bars": [[bar, 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]],
         "quote": {"bid": 2100.4, "ask": 2100.6, "server_time": int(now.timestamp()) - 2}},
        parse_server_timezone("Etc/UTC"))
    # A buy whose entry window is open now (the scan itself is tested in tests/test_live/test_opportunities.py).
    t_now = pd.Timestamp(now)
    opp = op.Opportunity("MLH-1", "0.1", "MLH1-test-long", "long", t_now - pd.Timedelta(minutes=18),
                         t_now - pd.Timedelta(minutes=3), 2100.2, 2095.0, 2110.0, t_now + pd.Timedelta(hours=5), "test")
    monkeypatch.setattr(scanner, "run", lambda paths, now=None, record=True: op.Scan(t_now, [], [opp], 0))
    monkeypatch.setattr(scanner, "standings", lambda paths: {"MLH-1": op.standing(
        "FAIL", None, "FAIL", "2020-2022 out-of-sample check")})

    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Trade opportunities").run()
    assert not at.exception, at.exception
    from marketlab.live import journal as j
    from marketlab.instruments.model import InstrumentModel

    # Two trades already open in the journal: the limit of 2 at a time blocks approval, never the rejection.
    gold = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 100.0, 0.01, "USD", "test")
    book = j.Journal(live_dir / "live.sqlite")
    for _ in range(2):
        book.record_open(j.OpenRecord(direction="long", opened_at=t_now - pd.Timedelta(hours=1), entry_price=2100.0,
                                      lots=0.01, stop=2099.0, target=2102.0), gold, t_now)
    next(n for n in at.number_input if n.key == "prep_balance").set_value(10_000.0).run()
    text = " ".join(m.value for m in at.markdown)
    assert "Ticket: PASS" in text and "Account limits: FAIL" in text
    assert "You have 2 open trade(s); the limit is 2 at a time." in text and "2 of 2" in text
    assert next(b for b in at.button if b.key == "prep_approve").disabled

    next(s for s in at.selectbox if s.key == "reject_reason").set_value("Other").run()
    next(b for b in at.button if b.key == "prep_reject").click().run()
    assert any("write the reason in the note" in e.value for e in at.error)       # 'Other' needs a note
    next(t for t in at.text_input if t.key == "decision_note").set_value("already two trades open").run()
    next(b for b in at.button if b.key == "prep_reject").click().run()
    assert not at.exception, at.exception
    assert any("Rejected: decision 1." in s.value for s in at.success)
    at.run()
    assert any("Rejected at" in i.value and "already two trades open" in i.value for i in at.info)
    assert not any(b.key in ("prep_approve", "prep_reject") for b in at.button)


def test_my_trades_page_records_closes_and_corrects_a_trade(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from datetime import date, time

    _ready_dataset(tmp_path, ready_config_dir)
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(tmp_path / "live"))
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("My trades").run()
    assert not at.exception, at.exception
    assert any("No trades recorded yet" in m.value for m in at.markdown)

    def widget(kind, key):
        return next(w for w in getattr(at, kind) if w.key == key)

    # A buy not from a ticket (the test broker clock is UTC, so MT5 time = UTC).
    widget("selectbox", "open_none_strategy").set_value("MLH-2")
    widget("date_input", "open_none_opened_date").set_value(date(2026, 12, 1))
    widget("time_input", "open_none_opened_time").set_value(time(8, 2))
    widget("number_input", "open_none_price").set_value(2000.41)
    widget("number_input", "open_none_lots").set_value(0.20)
    widget("number_input", "open_none_stop").set_value(1995.31)
    widget("number_input", "open_none_target").set_value(2010.31)
    widget("button", "open_save").click().run()
    assert not at.exception, at.exception
    assert any("Saved as trade 1" in s.value for s in at.success)

    widget("date_input", "close_1_date").set_value(date(2026, 12, 1))
    widget("time_input", "close_1_time").set_value(time(11, 0))
    widget("number_input", "close_1_price").set_value(2010.31)
    widget("selectbox", "close_1_reason").set_value("take profit")
    widget("number_input", "close_1_profit").set_value(198.0)
    widget("number_input", "close_1_commission").set_value(-1.4)
    widget("button", "close_save").click().run()
    assert not at.exception, at.exception
    assert any("Trade 1 closed" in s.value for s in at.success)
    row = at.dataframe[0].value.iloc[0]
    # Net 198.00 - 1.40 = 196.60; risk (2000.41 - 1995.31) x 100 x 0.20 = 102.00; R = 1.93.
    assert row["Strategy"] == "MLH-2" and row["Net (USD)"] == 196.6 and row["R"] == 1.93 and row["Corrections"] == 0
    assert row["Opened (MT5)"] == "01 Dec 2026 08:02"

    # A correction without a reason is refused; with one it is a new version.
    widget("radio", "fix_part").set_value("Closing").run()
    widget("number_input", "fix_1_closed_profit").set_value(200.0)
    widget("button", "fix_close_save").click().run()
    assert any("needs a reason" in e.value for e in at.error)
    widget("text_input", "fix_1_creason").input("MT5 shows 200.00")
    widget("button", "fix_close_save").click().run()
    assert not at.exception, at.exception
    assert any("Trade 1 corrected" in s.value for s in at.success)
    row = at.dataframe[0].value.iloc[0]
    assert row["Net (USD)"] == 198.6 and row["Corrections"] == 1


def test_trading_results_page_seals_results_until_a_recorded_early_opening(monkeypatch, tmp_path: Path,
                                                                           ready_config_dir: Path) -> None:
    from tests.conftest import edit_yaml

    from marketlab.instruments.model import InstrumentModel
    from marketlab.live import journal as jn

    # A forward holdout that has not ended, as in the real settings.
    edit_yaml(ready_config_dir / "research.yaml",
              lambda d: d["periods"].update({"holdout": {"start": "2026-12-23", "end": "2099-12-31"}}))
    _ready_dataset(tmp_path, ready_config_dir)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    gold = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 50.0, 0.01, "USD", "test")
    book = jn.Journal(live_dir / "live.sqlite")
    t0 = pd.Timestamp("2026-12-28 08:02", tz="UTC")
    now = pd.Timestamp("2026-12-28 18:00", tz="UTC")
    tid = book.record_open(jn.OpenRecord("long", t0, 2000.41, 0.20, 1995.31, 2010.31, strategy="MLH-1"), gold, now)
    book.record_close(tid, jn.CloseRecord(t0 + pd.Timedelta(hours=2), 2010.31, "take profit", 198.0, -1.4), now)

    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Trading results").run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "How the trading was done" in [h.value for h in at.subheader]
    assert "Sealed" in text and "31 Dec 2099" in text
    assert "Your decisions" in [h.value for h in at.subheader]
    assert "1 recorded trade(s) don" in text and "come from an approved ticket" in text
    assert "196.60" not in text and not at.dataframe                       # no result anywhere while sealed

    def widget(kind, key):
        return next(w for w in getattr(at, kind) if w.key == key)

    widget("text_input", "open_confirm").input("open please")
    widget("text_input", "open_reason").input("testing")
    widget("button", "open_results").click().run()
    assert any("exactly" in e.value for e in at.error)
    assert da.holdout_events(da.Paths.from_environment()).empty           # a refusal records nothing

    widget("text_input", "open_confirm").input("I am opening the live results before the final evaluation")
    widget("button", "open_results").click().run()
    assert not at.exception, at.exception
    assert any("holdout event 1" in s.value for s in at.success)
    table = at.dataframe[0].value.set_index("Strategy")
    assert table.loc["MLH-1", "Net (USD)"] == 196.6 and table.loc["MLH-1", "Closed trades"] == 1
    events = da.holdout_events(da.Paths.from_environment())
    assert events.iloc[0]["event_type"] == "accessed" and "testing" in events.iloc[0]["reason"]


def test_home_page_shows_what_needs_attention_from_real_records(monkeypatch, tmp_path: Path,
                                                               ready_config_dir: Path) -> None:
    from datetime import datetime, timezone

    from marketlab.instruments.model import InstrumentModel
    from marketlab.live import journal as jn
    from marketlab.live import opportunities as op
    from marketlab.live.feed import LiveStore
    from marketlab.timeutils import parse_server_timezone

    _ready_dataset(tmp_path, ready_config_dir)
    live_dir = tmp_path / "live"
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(live_dir))
    now = datetime.now(timezone.utc)
    t_now = pd.Timestamp(now)
    bar = int((t_now.floor("15min") - pd.Timedelta(minutes=15)).value // 10**9)
    store = LiveStore(live_dir / "live.sqlite")
    for k, bid in enumerate((2100.4, 2100.5)):                    # a changing price: the market is live
        store.accept_message({"version": 1, "symbol": "XAUUSD.m", "timeframe": "M15", "source": "mac",
                              "bars": [[bar, 2100.0, 2101.0, 2099.0, 2100.5, 5, 20]],
                              "quote": {"bid": bid, "ask": bid + 0.2, "server_time": int(now.timestamp()) - 2}},
                             parse_server_timezone("Etc/UTC"), now=now - pd.Timedelta(seconds=10 - 5 * k))
    opp = op.Opportunity("MLH-1", "0.1", "MLH1-home", "long", t_now - pd.Timedelta(minutes=18),
                         t_now - pd.Timedelta(minutes=3), 2100.2, 2095.0, 2110.0, t_now + pd.Timedelta(hours=5), "t")
    op.OpportunityLog(live_dir / "live.sqlite").record([opp], {"MLH-1": op.standing("FAIL", None)}, [], t_now)
    gold = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 100.0, 0.01, "USD", "test")
    jn.Journal(live_dir / "live.sqlite").record_open(
        jn.OpenRecord("long", t_now - pd.Timedelta(hours=1), 2100.0, 0.01, None, None), gold, t_now)

    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       ready_config_dir).run(), PASSWORD)
    assert not at.exception, at.exception
    assert at.sidebar.radio[0].value == "Dashboard"
    text = " ".join(m.value for m in at.markdown)
    assert "Trade(s) 1 have no stop loss recorded" in text
    assert "MLH-1 signalled a BUY that is in its 15-minute entry window now" in text
    assert "The live feed is" not in text                          # the feed is live
    assert ">Opportunities now<" in text and "Needs you" in text
    assert "Record the stop loss of every open trade" in text      # first step to review
    assert [h.value for h in at.subheader][:2] == ["Needs your attention", "The market"]

    next(b for b in at.button if b.key == "home_attention_0").click().run()     # "Open" goes to the page
    assert not at.exception, at.exception
    assert at.sidebar.radio[0].value == "My trades"

    at.sidebar.radio[0].set_value("Activity").run()
    assert not at.exception, at.exception
    table = at.dataframe[0].value
    assert any("MLH-1 v0.1 BUY signal seen" in e for e in table["What happened"])
    assert any(e.startswith("2 messages from MT5 (mac)") for e in table["What happened"])
    at.sidebar.radio[0].set_value("Glossary").run()
    next(t for t in at.text_input if t.key == "glossary_search").set_value("entry window").run()
    assert any("Entry window" in m.value for m in at.markdown) and not any("**Spread**" in m.value for m in at.markdown)
