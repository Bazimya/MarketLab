"""The dashboard's buttons: each one calls the same engine code as the command line.

Nothing is calculated here. These functions only:
  - save an uploaded file to a temporary folder and hand it to the raw-data importer
    (which copies it into data/raw/, read-only, and never replaces an existing file);
  - run the existing data check and data processing;
  - run the guided import (marketlab.data.importer);
  - run a validation or a single backtest through marketlab.research.jobs (the same code as the command line).

The final holdout is NOT available here on purpose: it stays a deliberate command-line step.

Actions can be switched off with MARKETLAB_UI_ACTIONS=off, for a copy that should only show results.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from marketlab.config import load_config
from marketlab.data.formats import TIMEFRAME_MINUTES, load_data_formats
from marketlab.data.pipeline import process_raw_file, validate_raw_file
from marketlab.data.raw_store import import_raw_file, raw_dir
from marketlab.data import importer
from marketlab.research.registry import ExperimentRegistry
from marketlab.research.jobs import BacktestJob, BacktestRequest, ValidationJob, run_dataset_validation, run_single_backtest
from marketlab.ui.data_access import Paths

TIMEFRAMES = list(TIMEFRAME_MINUTES)
ALLOWED_SUFFIXES = importer.ALLOWED_SUFFIXES


def actions_enabled() -> bool:
    return os.environ.get("MARKETLAB_UI_ACTIONS", "on").strip().lower() not in {"off", "0", "false", "no"}


def safe_file_name(name: str) -> str:
    """Keep only the base name, with plain characters (see marketlab.data.importer.safe_file_name)."""
    return importer.safe_file_name(name)


def guess_timeframe(name: str) -> Optional[str]:
    return importer.guess_timeframe(name)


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
             exclude_error_rows: bool = False, version_id: str = "") -> ValidationJob:
    config = load_config(paths.config_dir)
    return run_dataset_validation(
        dataset_id, config=config, data_root=paths.data_root, db_path=paths.db_path, report_dir=paths.report_dir,
        strategy_name=strategy_name, parameter_sensitivity=parameter_sensitivity,
        exclude_error_rows=exclude_error_rows, version_id=version_id,
    )


def create_version(paths: Paths, *, base_name: str, change_type: str, change: dict, reason: str,
                   evidence: Optional[dict] = None, label: str = "") -> dict:
    from marketlab.research import experimental
    return experimental.create_version(ExperimentRegistry(paths.db_path), base_name, change_type, change, reason,
                                       evidence, label=label)


def turn_idea_into_version(paths: Paths, idea) -> dict:
    from marketlab.research import proposals
    config = load_config(paths.config_dir)
    return proposals.turn_into_version(ExperimentRegistry(paths.db_path), idea,
                                       int(config.research.acceptance_criteria.min_trades))


def dismiss_idea(paths: Paths, idea, note: str) -> int:
    from marketlab.research import proposals
    return proposals.dismiss(ExperimentRegistry(paths.db_path), idea, note)


def reopen_idea(paths: Paths, idea) -> int:
    from marketlab.research import proposals
    return proposals.reopen(ExperimentRegistry(paths.db_path), idea)


def decide_version(paths: Paths, version_id: str, decision: str, note: str) -> int:
    """The owner's decision on an experimental version. Only the dashboard offers this."""
    from marketlab.research import experimental
    return experimental.record_decision(ExperimentRegistry(paths.db_path), version_id, decision, note)


def open_folder(folder: Path) -> None:
    """Show a folder in Finder (on the owner's Mac only)."""
    import subprocess

    subprocess.run(["open", str(folder)], check=False)


def check_upload(content: bytes, fmt, timeframe: str, paths: Paths):
    return importer.check(content, fmt, timeframe, load_data_formats(paths.config_dir))


def import_upload(*, file_name: str, content: bytes, instrument: str, timeframe: str, server_timezone: str, fmt,
                  paths: Paths) -> importer.ImportOutcome:
    config = load_config(paths.config_dir)
    return importer.run_import(file_name=file_name, content=content, instrument=instrument, timeframe=timeframe,
                               server_timezone=server_timezone, fmt=fmt, formats=load_data_formats(paths.config_dir),
                               sessions=config.sessions, data_root=paths.data_root)


def run_backtest(request: BacktestRequest, paths: Paths) -> BacktestJob:
    return run_single_backtest(request, config=load_config(paths.config_dir), data_root=paths.data_root,
                               db_path=paths.db_path, report_dir=paths.report_dir)


def open_live_results_early(paths: Paths, holdout_start, holdout_end, confirmation: str, reason: str) -> int:
    """Stage 9: record the owner's deliberate early opening of live results as a permanent holdout event."""
    from marketlab.live import outcomes

    return outcomes.open_early(ExperimentRegistry(paths.db_path), holdout_start, holdout_end, confirmation, reason)
