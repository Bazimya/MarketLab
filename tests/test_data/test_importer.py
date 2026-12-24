"""Guided import: detection, mapping, preview, check-without-storing, import, history, immutability."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from marketlab.config import load_config
from marketlab.data import importer
from marketlab.data.formats import load_data_formats
from tests.test_research.test_validate_command import _write_mt5_export


def _mt5(tmp_path: Path) -> bytes:
    _write_mt5_export(tmp_path / "src.csv", "15min", "2024-01-01", "2024-01-31 23:45")
    return (tmp_path / "src.csv").read_bytes()


def _import(tmp_path: Path, config_dir: Path, content: bytes, name: str = "XAUUSD_M15_jan.csv",
            zone: str = "Etc/UTC", fmt=None):
    s = importer.sniff(content)
    fmt = fmt or importer.build_format(s, s.mapping, s.datetime_formats[0])
    return importer.run_import(file_name=name, content=content, instrument="XAUUSD", timeframe="M15",
                               server_timezone=zone, fmt=fmt, formats=load_data_formats(config_dir),
                               sessions=load_config(config_dir).sessions, data_root=tmp_path / "data")


def test_mt5_export_is_detected_as_the_configured_layout(tmp_path: Path, ready_config_dir: Path) -> None:
    s = importer.sniff(_mt5(tmp_path))
    assert s.delimiter == "\t" and s.encoding == "utf-8"
    assert s.mapping["date"] == "DATE" and s.mapping["time"] == "TIME" and s.mapping["spread"] == "SPREAD"
    assert s.datetime_formats == ["%Y.%m.%d %H:%M:%S"]
    fmt = importer.build_format(s, s.mapping, s.datetime_formats[0])
    assert importer.format_name_for(fmt, load_data_formats(ready_config_dir))[0] == "mt5_bars"


def test_other_layouts_are_mapped_and_named_stably(ready_config_dir: Path) -> None:
    content = b"Timestamp,Open,High,Low,Close,Volume\n2024-01-02 00:00,2000.1,2001,1999.5,2000.5,10\n" \
              b"2024-01-02 00:15,2000.5,2002,2000,2001.5,12\n"
    s = importer.sniff(content)
    assert s.delimiter == "," and s.mapping["datetime"] == "TIMESTAMP" and s.mapping["date"] is None
    assert s.datetime_formats == ["%Y-%m-%d %H:%M"]
    fmt = importer.build_format(s, s.mapping, s.datetime_formats[0])
    name, verified = importer.format_name_for(fmt, load_data_formats(ready_config_dir))
    assert name.startswith("custom_") and not verified
    assert importer.format_name_for(fmt, load_data_formats(ready_config_dir))[0] == name   # same layout, same name
    preview = importer.preview(content, fmt)
    assert preview["close"].tolist() == [2000.5, 2001.5] and preview.attrs["problems"] == []


def test_day_month_ambiguity_is_reported_not_guessed() -> None:
    s = importer.sniff(b"Date;Time;Open;High;Low;Close\n02/01/2024;00:00;1;2;0.5;1.5\n03/01/2024;00:00;1;2;0.5;1.5\n")
    assert "%d/%m/%Y %H:%M" in s.datetime_formats and "%m/%d/%Y %H:%M" in s.datetime_formats
    assert any("day/month" in n for n in s.notes)


@pytest.mark.parametrize("content, message", [
    (b"", "empty"), (b"\x00\x01\x02binary", "binary"), (b"just one line\n", "header"),
    (b"onecolumn\n1\n", "separator"),
])
def test_unreadable_files_are_refused(content: bytes, message: str) -> None:
    with pytest.raises(importer.ImportProblem, match=message):
        importer.sniff(content)


def test_missing_mapping_is_listed() -> None:
    s = importer.sniff(b"A,B,X\n1,2,3\n")
    with pytest.raises(importer.ImportProblem, match="date .*open, high, low, close"):
        importer.build_format(s, s.mapping, "%Y-%m-%d %H:%M")


@pytest.mark.parametrize("name, expected", [
    ("XAUUSD.m_M15_202209200100_202612232045", "XAUUSD.m_M15_202209200100_202612232045"),   # real MT5 name
    ("data.CSV", "data.csv"), ("../../etc/x.txt", "x.txt"), ("noextension", "noextension"),
])
def test_file_names(name: str, expected: str) -> None:
    assert importer.safe_file_name(name) == expected


@pytest.mark.parametrize("name", ["data.xlsx", "script.py", "a.html"])
def test_other_extensions_refused(name: str) -> None:
    with pytest.raises(importer.ImportProblem):
        importer.safe_file_name(name)


def test_check_stores_nothing(tmp_path: Path, ready_config_dir: Path) -> None:
    content = _mt5(tmp_path)
    s = importer.sniff(content)
    report = importer.check(content, importer.build_format(s, s.mapping, s.datetime_formats[0]), "M15",
                            load_data_formats(ready_config_dir))
    assert report.row_count == 23 * 96 and not (tmp_path / "data").exists()


def test_import_stores_read_only_builds_dataset_and_logs_history(tmp_path: Path, ready_config_dir: Path) -> None:
    content = _mt5(tmp_path)
    outcome = _import(tmp_path, ready_config_dir, content, zone="Europe/Athens")
    raw = tmp_path / "data" / "raw" / "XAUUSD" / "XAUUSD_M15_jan.csv"
    assert raw.read_bytes() == content and not raw.stat().st_mode & stat.S_IWUSR
    manifest = json.loads(outcome.result.manifest_path.read_text())
    assert manifest["timezone"]["server_clock"] == "Europe/Athens"
    assert manifest["timezone"]["source_of_clock_setting"] == "chosen by the user at import (dashboard)"
    assert manifest["processing"]["parameters"]["format_name"] == "mt5_bars"
    [entry] = importer.read_history(tmp_path / "data")
    assert entry["status"] == "imported" and entry["dataset_id"] == outcome.result.dataset_id
    assert entry["rows"] == 23 * 96 and entry["server_timezone"] == "Europe/Athens"

    again = _import(tmp_path, ready_config_dir, content, zone="Europe/Athens")       # same file: nothing new
    assert again.already_present and again.result.dataset_id == outcome.result.dataset_id

    other = content.replace(b"\t20\n", b"\t21\n")                                    # same name, other content
    third = _import(tmp_path, ready_config_dir, other, zone="Europe/Athens")
    assert third.file_name.startswith("XAUUSD_M15_jan__") and raw.read_bytes() == content   # original untouched
    assert len(importer.read_history(tmp_path / "data")) == 3


def test_failed_import_is_logged_without_server_paths(tmp_path: Path, ready_config_dir: Path) -> None:
    content = _mt5(tmp_path)
    with pytest.raises(importer.ImportProblem, match="not a valid IANA timezone"):
        _import(tmp_path, ready_config_dir, content, zone="Mars/Olympus")
    s = importer.sniff(content)
    wrong = importer.build_format(s, s.mapping, "%d/%m/%Y %H:%M")
    with pytest.raises(importer.ImportProblem) as failure:
        _import(tmp_path, ready_config_dir, content, fmt=wrong)
    assert str(tmp_path) not in str(failure.value)
    history = importer.read_history(tmp_path / "data")
    assert [h["status"] for h in history] == ["failed", "failed"]
    assert all(str(tmp_path) not in json.dumps(h) for h in history)


def test_dashboard_import_gives_the_same_dataset_as_the_command_line(tmp_path: Path, ready_config_dir: Path) -> None:
    """Re-importing a file in the app must land on the dataset the CLI built, not create a twin."""
    from tests.test_research.test_validate_command import _base_args, _import_and_process

    content = _mt5(tmp_path)
    (tmp_path / "XAUUSD_M15_jan.csv").write_bytes(content)
    cli_id = _import_and_process(tmp_path, _base_args(tmp_path, ready_config_dir), "XAUUSD_M15_jan.csv", "M15")
    zone = load_config(ready_config_dir).sessions.broker_server_timezone
    outcome = _import(tmp_path, ready_config_dir, content, zone=zone)
    assert outcome.already_present and outcome.result.dataset_id == cli_id
