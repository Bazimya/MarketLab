"""Raw-data immutability, manifests and the full processing pipeline."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

import pandas as pd
import pytest

from marketlab.__main__ import main
from marketlab.config import PROJECT_ROOT, SessionsConfig
from marketlab.data.formats import load_data_formats
from marketlab.data.pipeline import TimezoneUnresolvedError, process_raw_file
from marketlab.data.raw_store import RawDataError, import_raw_file, sha256_file

FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "mt5_bars_M1_SYNTHETIC.csv"
NY7 = SessionsConfig(broker_server_timezone="America/New_York +7h", broker_timezone_source="unit test")


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def imported(data_root: Path, tmp_path: Path) -> Path:
    source = tmp_path / "export" / "XAUUSD_M1_test.csv"
    source.parent.mkdir()
    shutil.copy(FIXTURE, source)
    return import_raw_file(source, "XAUUSD", data_root).path


def _process(raw: Path, data_root: Path, sessions=NY7, **kwargs):
    return process_raw_file(
        raw, instrument="XAUUSD", timeframe="M1", format_name="mt5_bars",
        formats=load_data_formats(), sessions=sessions, data_root=data_root, **kwargs,
    )


# --- raw store --------------------------------------------------------------------------


def test_import_copies_hashes_and_makes_read_only(imported: Path, data_root: Path) -> None:
    assert imported == data_root / "raw" / "XAUUSD" / "XAUUSD_M1_test.csv"
    assert sha256_file(imported) == sha256_file(FIXTURE)
    assert not os.stat(imported).st_mode & stat.S_IWUSR
    record = json.loads((data_root / "manifests" / "raw" / "XAUUSD__XAUUSD_M1_test.csv.json").read_text())
    assert record["sha256"] == sha256_file(FIXTURE)


def test_reimporting_identical_file_is_harmless(imported: Path, data_root: Path, tmp_path: Path) -> None:
    again = import_raw_file(tmp_path / "export" / "XAUUSD_M1_test.csv", "XAUUSD", data_root)
    assert again.already_present and again.path == imported


def test_different_file_with_same_name_is_refused(imported: Path, data_root: Path, tmp_path: Path) -> None:
    other = tmp_path / "other" / "XAUUSD_M1_test.csv"
    other.parent.mkdir()
    other.write_text("changed", encoding="utf-8")
    with pytest.raises(RawDataError, match="never replaced"):
        import_raw_file(other, "XAUUSD", data_root)
    assert sha256_file(imported) == sha256_file(FIXTURE)


def test_processing_a_file_outside_the_raw_store_is_refused(data_root: Path) -> None:
    with pytest.raises(RawDataError, match="Import it first"):
        _process(FIXTURE, data_root)


# --- pipeline ---------------------------------------------------------------------------


def test_unresolved_timezone_blocks_processing(imported: Path, data_root: Path) -> None:
    with pytest.raises(TimezoneUnresolvedError, match="UNRESOLVED"):
        _process(imported, data_root, sessions=SessionsConfig())
    assert not (data_root / "processed").exists()


def test_processing_keeps_every_row_and_converts_to_utc(imported: Path, data_root: Path) -> None:
    result = _process(imported, data_root)
    out = pd.read_csv(result.processed_path, keep_default_na=False)
    assert len(out) == 13  # nothing deleted
    # Hand check: NY+7 in January = UTC+2. Server Fri 21:57 -> 19:57 UTC; Mon 01:00 -> Sun 23:00 UTC.
    assert out.loc[0, "time_utc"] == "2024-01-12T19:57:00Z"
    assert out.loc[0, "time_server"] == "2024-01-12 21:57:00"
    assert out.loc[4, "time_utc"] == "2024-01-14T23:00:00Z"
    assert out.loc[7, "flags"] == "invalid_ohlc;"  # line 9
    assert out.loc[0, "flags"] == ""


def test_raw_file_is_unchanged_after_processing(imported: Path, data_root: Path) -> None:
    before = sha256_file(imported)
    _process(imported, data_root, resample_to=["M5"])
    assert sha256_file(imported) == before


def test_manifest_records_provenance(imported: Path, data_root: Path) -> None:
    result = _process(imported, data_root)
    manifest = json.loads(result.manifest_path.read_text())
    assert manifest["source"]["sha256"] == sha256_file(imported)
    assert manifest["source"]["format_verified"] is False
    assert manifest["result"]["sha256"] == sha256_file(result.processed_path)
    assert manifest["timezone"]["server_clock"] == "America/New_York +7h"
    assert manifest["records"]["total"] == 13 and manifest["records"]["rows_with_errors"] == 5
    assert manifest["records"]["flag_counts"]["invalid_ohlc"] == 1
    assert manifest["processing"]["software"]["pandas"] == pd.__version__
    assert "processed_at" in manifest and manifest["instrument"] == "XAUUSD" and manifest["timeframe"] == "M1"


def test_rerun_gives_same_dataset_and_changed_settings_give_a_new_one(imported: Path, data_root: Path) -> None:
    first = _process(imported, data_root)
    second = _process(imported, data_root)
    assert first.dataset_id == second.dataset_id
    other_clock = SessionsConfig(broker_server_timezone="Europe/London")
    third = _process(imported, data_root, sessions=other_clock)
    assert third.dataset_id != first.dataset_id and first.processed_path.exists()


def test_resampled_dataset_has_its_own_manifest(imported: Path, data_root: Path) -> None:
    result = _process(imported, data_root, resample_to=["M5"], resample_boundary="utc")
    child = result.resampled[0]
    manifest = json.loads(Path(child["manifest"]).read_text())
    assert manifest["parent_dataset_id"] == result.dataset_id
    assert manifest["processing"]["details"]["excluded"]["error_flagged_rows"] == 5
    candles = pd.read_csv(child["path"])
    assert candles["source_bar_count"].sum() == child["source_rows_used"]


# --- command line -------------------------------------------------------------------------


def test_cli_import_and_validate(tmp_path: Path, capsys) -> None:
    logs = str(tmp_path / "logs")
    root = str(tmp_path / "data")
    assert main(["--log-dir", logs, "--data-root", root, "data", "import", str(FIXTURE)]) == 0
    raw = tmp_path / "data" / "raw" / "XAUUSD" / FIXTURE.name
    assert raw.is_file()
    assert main(["--log-dir", logs, "data", "validate", str(raw), "--timeframe", "M1"]) == 0
    out = capsys.readouterr().out
    assert "not yet verified" in out and "invalid_ohlc: 1" in out


def test_cli_process_without_timezone_fails_cleanly(tmp_path: Path, unready_config_dir: Path) -> None:
    logs = str(tmp_path / "logs")
    root = str(tmp_path / "data")
    main(["--log-dir", logs, "--data-root", root, "data", "import", str(FIXTURE)])
    raw = tmp_path / "data" / "raw" / "XAUUSD" / FIXTURE.name
    # A config without a broker timezone: processing must refuse with exit code 1.
    assert main(["--config-dir", str(unready_config_dir), "--log-dir", logs, "--data-root", root,
                 "data", "process", str(raw), "--timeframe", "M1"]) == 1


# --- recorded exclusion -----------------------------------------------------------------------------------------------


def test_exclusion_leaves_out_early_rows_records_them_and_keeps_raw(imported: Path, data_root: Path) -> None:
    before = sha256_file(imported)
    full = _process(imported, data_root)
    cut = _process(imported, data_root, exclude_before=pd.Timestamp("2024-01-15 01:00"),
                   exclusion_reason="test: rows before Monday left out")
    assert sha256_file(imported) == before                                   # the raw file is never changed
    assert cut.dataset_id != full.dataset_id                                 # a cut dataset never shares an id
    out = pd.read_csv(cut.processed_path, keep_default_na=False)
    whole = pd.read_csv(full.processed_path, keep_default_na=False)
    kept = whole[whole["time_server"] >= "2024-01-15 01:00:00"]
    assert len(out) == len(kept) and len(out) < len(whole)
    assert out["source_line"].tolist() == kept["source_line"].tolist()      # original line numbers kept
    assert out["flags"].tolist() == kept["flags"].tolist()                   # flags still line up with their rows
    manifest = json.loads(cut.manifest_path.read_text())
    excluded = manifest["records"]["excluded"]
    assert excluded["rows"] == len(whole) - len(kept) and excluded["reason"] == "test: rows before Monday left out"
    assert excluded["first"] == whole["time_server"].iloc[0]
    assert excluded["last"] == whole[whole["time_server"] < "2024-01-15 01:00:00"]["time_server"].iloc[-1]
    assert manifest["processing"]["parameters"]["exclude_before_server_time"] == "2024-01-15 01:00:00"
    assert "none" in json.loads(full.manifest_path.read_text())["records"]["excluded"]


def test_exclusion_needs_a_reason_and_a_server_clock_time(imported: Path, data_root: Path) -> None:
    with pytest.raises(ValueError, match="reason"):
        _process(imported, data_root, exclude_before=pd.Timestamp("2024-01-15 01:00"), exclusion_reason=" ")
    with pytest.raises(ValueError, match="without a timezone"):
        _process(imported, data_root, exclude_before=pd.Timestamp("2024-01-15 01:00", tz="UTC"), exclusion_reason="x")
    assert not (data_root / "processed").exists()


def test_uncut_dataset_id_is_unchanged_by_the_new_option(imported: Path, data_root: Path) -> None:
    # The id of an uncut dataset must not move, or every earlier experiment would point at a "new" dataset.
    assert _process(imported, data_root).dataset_id == _process(imported, data_root, exclude_before=None).dataset_id
