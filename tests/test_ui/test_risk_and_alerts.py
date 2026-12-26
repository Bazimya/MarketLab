"""Risk management page, and the Settings sections for background jobs and phone alerts."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from marketlab import alerts
from marketlab.ui import auth
from tests.test_ui.test_actions import _ready_dataset
from tests.test_ui.test_dashboard import PASSWORD, _app, _sign_in


def _signed_in(monkeypatch, tmp_path: Path, config_dir: Path):
    _ready_dataset(tmp_path, config_dir)
    monkeypatch.setenv("MARKETLAB_LIVE_DIR", str(tmp_path / "live"))
    return _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), config_dir).run(),
                    PASSWORD)


def _text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def test_risk_page_without_trades_shows_the_limits_and_room(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    at = _signed_in(monkeypatch, tmp_path, ready_config_dir)
    at.sidebar.radio[0].set_value("Risk management").run()
    assert not at.exception, at.exception
    limits = at.dataframe[0].value.set_index("Limit")["Setting"]
    assert limits["Daily loss limit"] == "3.5% of the balance" and limits["Open risk"] == "2.5% of the balance"
    assert limits["Open trades"] == "2" and limits["Exposure"] == "20 × the balance"
    text = _text(at)
    assert "0 of 2" in text and "350.00 USD" in text          # room today: 3.5% of the 10,000 starting balance
    assert "No open trades are recorded" in text
    assert any("fits the limits" in m.value for m in at.markdown)


def test_risk_page_counts_an_open_trade_and_refuses_past_a_limit(monkeypatch, tmp_path: Path,
                                                                 ready_config_dir: Path) -> None:
    from marketlab.instruments.model import InstrumentModel
    from marketlab.live import journal as jn

    live_dir = tmp_path / "live"
    gold = InstrumentModel("XAUUSD", 0.01, 1.0, 2, 0.01, 50.0, 0.01, "USD", "test")
    now = pd.Timestamp.now(tz="UTC")
    jn.Journal(live_dir / "live.sqlite").record_open(
        jn.OpenRecord("long", now - pd.Timedelta(hours=1), 2000.41, 0.20, 1995.31, 2010.31, strategy="MLH-1"),
        gold, now)
    at = _signed_in(monkeypatch, tmp_path, ready_config_dir)
    at.sidebar.radio[0].set_value("Risk management").run()
    assert not at.exception, at.exception
    row = at.dataframe[1].value.iloc[0]
    # Risk (2000.41 - 1995.31 + 0.05 slippage) x 100 x 0.20 = 103.00, + commission 3.5 x 2 sides x 0.20 = 1.40,
    # = 104.40; value 2000.41 x 100 x 0.20 = 40,008.20.
    assert row["Side"] == "BUY" and row["Loss if the stop is hit (USD)"] == 104.4
    assert row["Position value (USD)"] == 40008.2
    text = _text(at)
    assert "1 of 2" in text and "4.0×" in text and "40,008.20 USD open" in text
    assert "104.40 USD" in text and "245.60 USD" in text      # room: 350.00 - 104.40

    # At a 1,000 USD balance the open trade alone is past the open-risk limit (25.00) and 40 times the balance.
    next(n for n in at.number_input if n.key == "risk_balance").set_value(1000.0).run()
    assert not at.exception, at.exception
    text = _text(at)
    assert "No new trade can be approved until this changes" in text
    assert "40.0 times the balance (limit 20 times" in text

    next(b for b in at.button if b.key == "risk_journal").click().run()
    assert at.sidebar.radio[0].value == "My trades"


class _Answer:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_settings_shows_the_schedule_and_creates_and_tests_an_alert_channel(monkeypatch, tmp_path: Path,
                                                                            ready_config_dir: Path) -> None:
    sent = []
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda request, timeout: sent.append(request) or _Answer())
    at = _signed_in(monkeypatch, tmp_path, ready_config_dir)
    at.sidebar.radio[0].set_value("Settings").run()
    assert not at.exception, at.exception
    text = _text(at)
    assert "Research cycle" in text and "Alert check" in text
    assert "every 30 minutes" in text and "02:30 UTC" in text   # the defaults (no config/schedule.yaml in the test)
    assert not at.code and not any(b.key == "alerts_test" for b in at.button)

    next(b for b in at.button if b.key == "alerts_create").click().run()
    assert not at.exception, at.exception
    topic = alerts.channel_info(tmp_path / "live")["topic"]
    assert [c.value for c in at.code] == [topic]                 # shown once, on this page only
    assert next(b for b in at.button if b.key == "alerts_create").label == "Replace the alert channel"

    next(b for b in at.button if b.key == "alerts_test").click().run()
    assert not at.exception, at.exception
    assert any("Test alert sent" in s.value for s in at.success)
    assert len(sent) == 1 and sent[0].full_url == f"https://ntfy.sh/{topic}"
    assert sent[0].get_header("Title") == "MarketLab: test alert"

    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda request, timeout: (_ for _ in ()).throw(OSError()))
    next(b for b in at.button if b.key == "alerts_test").click().run()
    assert any("could not be sent: OSError" in e.value for e in at.error)
    assert topic not in " ".join(e.value for e in at.error)


def test_activity_lists_alerts(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    from marketlab.live.opportunities import LOG_FILE

    log = alerts.AlertLog(tmp_path / "live" / LOG_FILE)
    log.record(pd.Timestamp("2026-12-28 08:00", tz="UTC"), "feed", "sent", "blocked", "The live feed has stopped.")
    log.record(pd.Timestamp("2026-12-28 08:10", tz="UTC"), "feed", "cleared", "blocked", "The live feed has stopped.")
    at = _signed_in(monkeypatch, tmp_path, ready_config_dir)
    at.sidebar.radio[0].set_value("Activity").run()
    assert not at.exception, at.exception
    events = list(at.dataframe[0].value["What happened"])
    assert "Alert sent: The live feed has stopped." in events and "An alerted problem cleared" in events
