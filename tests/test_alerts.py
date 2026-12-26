"""Phone alerts (marketlab/alerts.py): the channel file, once-per-problem sending, clearing, retries, the per-run cap,
and that no message carries a number. A fake sender stands in for ntfy: no test touches the network."""

from __future__ import annotations

import re
import sqlite3
import stat
from pathlib import Path

import pandas as pd
import pytest

from marketlab import alerts
from marketlab.ui import home
from tests.test_ui.test_home import _facts

NOW = pd.Timestamp("2026-12-28 09:00", tz="UTC")


class Fake:
    def __init__(self, fail: int = 0) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    def __call__(self, channel, title, message, priority) -> None:
        if self.fail:
            self.fail -= 1
            raise OSError("no connection")
        self.sent.append((title, message, priority))


def _item(key: str, level: str = "warning", alert: str = "Something needs you.") -> home.Item:
    return home.Item(level, "text", "Live market", "step", key, alert)


def test_channel_is_random_private_and_replaceable(tmp_path: Path) -> None:
    assert alerts.channel_info(tmp_path) is None
    first = alerts.create_channel(tmp_path, NOW)
    assert re.fullmatch(r"marketlab-[A-Za-z0-9]{22}", first["topic"]) and first["server"] == "https://ntfy.sh"
    assert stat.S_IMODE((tmp_path / alerts.CHANNEL_FILE).stat().st_mode) == 0o600
    second = alerts.create_channel(tmp_path, NOW)
    assert second["topic"] != first["topic"] and alerts.channel_info(tmp_path) == second
    fake = Fake()
    alerts.send_test(tmp_path, fake)
    assert fake.sent == [("MarketLab: test alert", "Alerts from MarketLab reach this phone.", "default")]
    with pytest.raises(ValueError, match="No alert channel"):
        alerts.send_test(tmp_path / "none", fake)


def test_one_alert_per_problem_until_it_clears_and_comes_back(tmp_path: Path) -> None:
    log, channel, fake = alerts.AlertLog(tmp_path / "live.sqlite"), {"topic": "t", "server": "s"}, Fake()
    feed = _item("feed", "blocked", "The live feed has stopped.")
    note = home.Item("info", "text", "Strategies", "", "note", "never sent")
    assert alerts.dispatch([feed, note], log, channel, NOW, fake) == {"sent": 1, "failed": 0, "cleared": 0,
                                                                      "still_active": 0}
    assert fake.sent == [("MarketLab: something is blocked", "The live feed has stopped.", "high")]
    assert alerts.dispatch([feed], log, channel, NOW, fake)["still_active"] == 1 and len(fake.sent) == 1
    assert alerts.dispatch([], log, channel, NOW, fake)["cleared"] == 1                  # the feed came back
    assert alerts.dispatch([], log, channel, NOW, fake)["cleared"] == 0                  # cleared once only
    alerts.dispatch([feed], log, channel, NOW, fake)                                     # it stopped again
    assert len(fake.sent) == 2
    assert log.entries()["event"].tolist() == ["sent", "cleared", "sent"]


def test_a_failed_send_is_recorded_and_retried(tmp_path: Path) -> None:
    log, channel = alerts.AlertLog(tmp_path / "live.sqlite"), {"topic": "t", "server": "s"}
    fake = Fake(fail=1)
    assert alerts.dispatch([_item("a")], log, channel, NOW, fake)["failed"] == 1
    assert alerts.dispatch([_item("a")], log, channel, NOW, fake)["sent"] == 1
    events = log.entries()
    assert events["event"].tolist() == ["sent", "failed"] and events["detail"].tolist() == ["", "OSError"]


def test_at_most_five_per_check_and_items_without_alert_text_are_skipped(tmp_path: Path) -> None:
    log, channel, fake = alerts.AlertLog(tmp_path / "live.sqlite"), {"topic": "t", "server": "s"}, Fake()
    items = [_item(f"k{i}") for i in range(7)] + [_item("silent", alert="")]
    assert alerts.dispatch(items, log, channel, NOW, fake)["sent"] == 5
    assert alerts.dispatch(items, log, channel, NOW, fake)["sent"] == 2                  # the rest next time
    assert all(m != "" for _, m, _ in fake.sent) and len(fake.sent) == 7


def test_the_log_is_append_only(tmp_path: Path) -> None:
    alerts.AlertLog(tmp_path / "live.sqlite").record(NOW, "k", "sent", "warning", "x")
    conn = sqlite3.connect(tmp_path / "live.sqlite", isolation_level=None)
    for sql in ("UPDATE alerts SET event='cleared'", "DELETE FROM alerts"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)
    conn.close()


def test_every_alert_the_rules_can_raise_has_a_stable_key_and_no_number_in_it() -> None:
    f = _facts(feed_state="STALE", feed_message="Last message 12 minutes ago at 2101.35.", old_scripts=["mac"],
               research={"jobs_failed_today": 2, "awaiting_forward_test": 0},
               opportunities_now=[home.OpportunityNow("MLH-1", "long", False, "MLH1-2026-12-28")],
               open_without_stop=[4], approved_not_recorded=[NOW - pd.Timedelta(hours=1)])
    sent = [i for i in home.attention(f) if i.level in alerts.LEVELS and i.alert]
    assert {i.key for i in sent} == {"feed", "no-stop:4", "opportunity:MLH-1:MLH1-2026-12-28", "unrecorded:1",
                                     "research-failed:2026-12-28"}
    number = re.compile(r"(?<![A-Za-z])\d")                          # a number, not the 5 in "MT5"
    assert all(not number.search(i.alert) for i in sent), [i.alert for i in sent]   # no price, balance, lot or count
    assert number.search("at 2101.35") and not number.search("Is MT5 running?")
    assert [i.key for i in home.attention(f)] == [i.key for i in home.attention(f)]   # the same facts, the same keys


def test_run_without_a_channel_sends_nothing(tmp_path: Path) -> None:
    from marketlab.ui import data_access as da

    paths = da.Paths(config_dir=Path("config"), db_path=tmp_path / "db.sqlite", data_root=tmp_path / "data",
                     report_dir=tmp_path / "r", live_dir=tmp_path / "live")
    fake = Fake()
    assert alerts.run(paths, NOW, fake) == "no alert channel yet: create one on the Settings page"
    assert fake.sent == [] and not (tmp_path / "live").exists()
