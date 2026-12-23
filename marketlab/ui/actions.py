"""The dashboard's buttons: each one calls the same engine code as the command line.

Nothing is calculated here. These functions only:
  - save an uploaded file to a temporary folder and hand it to the raw-data importer
    (which copies it into data/raw/, read-only, and never replaces an existing file);
  - run the existing data check and data processing;
  - run a validation through marketlab.research.jobs (the same path as `python -m marketlab validate`).

The final holdout is NOT available here on purpose: it stays a deliberate command-line step.

Actions can be switched off with MARKETLAB_UI_ACTIONS=off (the online server does this, because it
only shows results that were published to it).
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from marketlab.config import load_config
from marketlab.data.formats import TIMEFRAME_MINUTES, load_data_formats
from marketlab.data.pipeline import process_raw_file, validate_raw_file
from marketlab.data.raw_store import import_raw_file, raw_dir
from marketlab.research.jobs import ValidationJob, run_dataset_validation
from marketlab.ui.data_access import Paths

TIMEFRAMES = list(TIMEFRAME_MINUTES)
ALLOWED_SUFFIXES = {".csv", ".txt"}


def actions_enabled() -> bool:
    return os.environ.get("MARKETLAB_UI_ACTIONS", "on").strip().lower() not in {"off", "0", "false", "no"}


def safe_file_name(name: str) -> str:
    """Keep only the base name, with plain characters (no folders, no hidden files)."""
    base = Path(name.replace("\\", "/")).name
    stem, suffix = os.path.splitext(base)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "export"
    suffix = suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError(f"only {', '.join(sorted(ALLOWED_SUFFIXES))} files exported from MT5 can be added")
    return stem + suffix


def guess_timeframe(name: str) -> Optional[str]:
    """MT5 names exports like XAUUSD_M15_202401020000_202412312345.csv."""
    match = re.search(r"(?:^|[_\-. ])(M1|M5|M15|M30|H1|H4|D1)(?=$|[_\-. ])", name.upper())
    return match.group(1) if match else None


@dataclass
class AddedFile:
    raw_path: Path
    sha256: str
    already_present: bool


def add_uploaded_file(file_name: str, content: bytes, paths: Paths, instrument: str = "XAUUSD") -> AddedFile:
    if not content:
        raise ValueError("the file is empty")
    name = safe_file_name(file_name)
    with tempfile.TemporaryDirectory(prefix="marketlab-upload-") as folder:
        temp = Path(folder) / name
        temp.write_bytes(content)
        raw = import_raw_file(temp, instrument, paths.data_root)
    return AddedFile(raw.path, raw.sha256, raw.already_present)


def list_raw_files(paths: Paths, instrument: str = "XAUUSD") -> list[Path]:
    folder = raw_dir(paths.data_root, instrument)
    return sorted(p for p in folder.iterdir() if p.is_file()) if folder.exists() else []


def check_file(raw_path: Path, timeframe: str, paths: Paths):
    """Data check in the file's own server time (works before the broker timezone is known)."""
    formats = load_data_formats(paths.config_dir)
    return validate_raw_file(raw_path, timeframe, "mt5_bars", formats)


def prepare_dataset(raw_path: Path, timeframe: str, paths: Paths, instrument: str = "XAUUSD"):
    """Builds the UTC research dataset and its manifest. Needs the broker timezone in sessions.yaml."""
    config = load_config(paths.config_dir)
    formats = load_data_formats(paths.config_dir)
    return process_raw_file(raw_path, instrument=instrument, timeframe=timeframe, format_name="mt5_bars",
                            formats=formats, sessions=config.sessions, data_root=paths.data_root)


def run_test(dataset_id: str, paths: Paths, *, strategy_name: str = "MLH-1", parameter_sensitivity: bool = True,
             exclude_error_rows: bool = False) -> ValidationJob:
    config = load_config(paths.config_dir)
    return run_dataset_validation(
        dataset_id, config=config, data_root=paths.data_root, db_path=paths.db_path, report_dir=paths.report_dir,
        strategy_name=strategy_name, parameter_sensitivity=parameter_sensitivity,
        exclude_error_rows=exclude_error_rows,
    )


def open_folder(folder: Path) -> None:
    """Show a folder in Finder (on the owner's Mac only)."""
    import subprocess

    subprocess.run(["open", str(folder)], check=False)
