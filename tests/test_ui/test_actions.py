"""Dashboard buttons: they call the same engine code as the command line, keep raw data immutable,
never touch the final holdout, and are switched off where MARKETLAB_UI_ACTIONS=off."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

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
])
def test_safe_file_name(name: str, expected: str) -> None:
    assert actions.safe_file_name(name) == expected


@pytest.mark.parametrize("name", ["data.xlsx", "script.py", "noextension"])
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
    at.sidebar.radio[0].set_value("Run a test").run()
    assert not at.exception and at.selectbox[0].value["name"] == "MLH-2"      # newest strategy by default
    at.selectbox[0].set_value(at.selectbox[0].options[0]).run()                # options are labels in AppTest
    assert at.selectbox[1].value == dataset_id
    at.checkbox[0].uncheck().run()                      # no parameter sensitivity: faster test
    next(b for b in at.button if b.label == "Run the test").click().run()
    assert not at.exception, at.exception
    assert any("Verdict:" in m.value for m in at.markdown)

    summaries = [e for e in da.list_experiments(paths) if e.get("verdict")]
    assert len(summaries) == 1 and summaries[0]["dataset_id"] == dataset_id
    assert da.holdout_events(paths).empty                # the final holdout was never opened

    next(b for b in at.button if b.label == "See the full result").click().run()
    assert at.sidebar.radio[0].value == "Results" and at.selectbox[0].value == summaries[0]["experiment_id"]


def test_run_page_blocks_until_settings_are_ready(monkeypatch, tmp_path: Path, unready_config_dir: Path) -> None:
    at = _sign_in(_app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000),
                       unready_config_dir).run(), PASSWORD)
    at.sidebar.radio[0].set_value("Run a test").run()
    assert not at.exception and any("can't run until" in w.value for w in at.warning)
    assert not any(b.label == "Run the test" for b in at.button)
    next(b for b in at.button if b.label == "Go to settings").click().run()
    assert at.sidebar.radio[0].value == "Settings"


def test_actions_switched_off_online(monkeypatch, tmp_path: Path, ready_config_dir: Path) -> None:
    _ready_dataset(tmp_path, ready_config_dir)
    monkeypatch.setenv("MARKETLAB_UI_ACTIONS", "off")
    at = _app(monkeypatch, tmp_path, auth.hash_password(PASSWORD, iterations=1000), ready_config_dir).run()
    _sign_in(at, PASSWORD)
    for page in ("Add data", "Run a test"):
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception and "online view only shows published results" in at.info[0].value
        assert not any(b.label in {"Run the test", "Add and check this file"} for b in at.button)
    assert len(at.get("file_uploader")) == 0
