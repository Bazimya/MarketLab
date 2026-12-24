"""The processing pipeline: raw file -> validated UTC dataset (+ optional resampled datasets).

What this file does
-------------------
`validate_raw_file()` reads a file and checks it in its own server time. It needs no
timezone, so you can inspect a new export before the broker clock is known.

`process_raw_file()` is the full pipeline:
  1. read the raw file (it must already be in data/raw/) and record its hash;
  2. convert server time to UTC with the configured broker clock. It refuses to run
     while the clock is unresolved (CLAUDE.md §10: "mark it unresolved and ask me");
  3. validate. Every row is kept, and problems go into a `flags` column;
  4. write data/processed/<dataset_id>.csv and a manifest in data/manifests/;
  5. optionally build higher timeframes, each with its own file and manifest;
  6. re-hash the raw file to prove it wasn't changed.

Optional exclusion: `exclude_before` (a server-clock time) leaves out every raw row stamped earlier, for example
history the broker filled with daily bars stamped as M15. It needs a written reason. The cut is recorded in the
manifest (rows left out, their first and last time, the reason) and in the processing parameters, so the dataset id
differs from an uncut one. The raw file itself is never changed. Without it, every raw row is kept, as before.

The dataset_id contains the raw file's hash and a hash of the processing settings,
so the same input with the same settings always gives the same id, and a changed
setting gives a new dataset instead of overwriting the old one.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd

from marketlab import __version__
from marketlab.config import SessionsConfig
from marketlab.data.formats import DataFormatsConfig, timeframe_delta
from marketlab.data.raw_store import DEFAULT_DATA_ROOT, RawDataError, ensure_in_raw_store, sha256_file
from marketlab.data.reader import read_bars
from marketlab.data.resample import resample_bars
from marketlab.data.validation import ValidationReport, validate_bars
from marketlab.timeutils import ServerClock, parse_server_timezone, server_to_utc

PIPELINE_METHOD = "marketlab.data.pipeline/1"


class TimezoneUnresolvedError(Exception):
    """The broker server timezone isn't configured, so UTC conversion is impossible."""


class DatasetConflictError(Exception):
    """A processed file already exists with different content. It is never overwritten."""


@dataclass
class ProcessResult:
    dataset_id: str
    processed_path: Path
    manifest_path: Path
    report: ValidationReport
    resampled: list[dict[str, Any]] = field(default_factory=list)


def _software() -> dict[str, str]:
    return {
        "marketlab": __version__,
        "python": sys.version.split()[0],
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "platform": platform.platform(),
    }


def _short_hash(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _write_once(path: Path, content: bytes) -> str:
    """Write a file unless an identical one exists. Refuse to replace a different one."""
    new_hash = hashlib.sha256(content).hexdigest()
    if path.exists():
        if sha256_file(path) == new_hash:
            return new_hash
        raise DatasetConflictError(f"{path} already exists with different content; it won't be overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return new_hash


def _iso_utc(series: pd.Series) -> pd.Series:
    return series.dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_raw_file(
    path: Path, timeframe: str, format_name: str, formats: DataFormatsConfig
) -> ValidationReport:
    """Validate a file in its own (server) time, without converting to UTC."""
    bars, read_flags = read_bars(path, formats.get(format_name))
    return validate_bars(
        bars,
        timeframe,
        time_column="time_server",
        clock_label="server time (not converted)",
        outlier_threshold=formats.validation.outlier_threshold,
        initial_flags=read_flags,
    )


def process_raw_file(
    raw_path: Path,
    *,
    instrument: str,
    timeframe: str,
    format_name: str,
    formats: DataFormatsConfig,
    sessions: SessionsConfig,
    data_root: Path = DEFAULT_DATA_ROOT,
    resample_to: Sequence[str] = (),
    resample_boundary: str = "server",
    exclude_before: Optional[pd.Timestamp] = None,
    exclusion_reason: str = "",
) -> ProcessResult:
    timeframe_delta(timeframe)  # validates the name
    if exclude_before is not None:
        exclude_before = pd.Timestamp(exclude_before)
        if exclude_before.tzinfo is not None:
            raise ValueError("exclude_before is a server-clock time: give it without a timezone")
        if not exclusion_reason.strip():
            raise ValueError("leaving rows out needs a written reason (CLAUDE.md Rule 2)")
    raw_path = ensure_in_raw_store(raw_path, data_root)
    if sessions.broker_server_timezone is None:
        raise TimezoneUnresolvedError(
            "broker_server_timezone is not set in config/sessions.yaml. The dataset's timezone is "
            "UNRESOLVED, so it can't be converted to UTC. Confirm your broker's server clock first."
        )
    clock: ServerClock = parse_server_timezone(sessions.broker_server_timezone)
    fmt = formats.get(format_name)
    raw_hash_before = sha256_file(raw_path)

    bars, read_flags = read_bars(raw_path, fmt)
    exclusion: Optional[dict[str, Any]] = None
    if exclude_before is not None:
        cut = (bars["time_server"] < exclude_before).to_numpy()
        left_out = bars.loc[cut, "time_server"]
        exclusion = {
            "rule": f"raw rows stamped before {exclude_before:%Y-%m-%d %H:%M:%S} server time are left out",
            "reason": exclusion_reason.strip(),
            "rows": int(cut.sum()),
            "first": None if left_out.empty else f"{left_out.min():%Y-%m-%d %H:%M:%S}",
            "last": None if left_out.empty else f"{left_out.max():%Y-%m-%d %H:%M:%S}",
        }
        bars = bars.loc[~cut].reset_index(drop=True)
        read_flags = {name: np.asarray(mask)[~cut] for name, mask in read_flags.items()}
    utc, ambiguous, nonexistent = server_to_utc(bars["time_server"], clock)
    bars["time_utc"] = utc
    read_flags["ambiguous_local_time"] = ambiguous.to_numpy()
    read_flags["nonexistent_local_time"] = nonexistent.to_numpy()

    report = validate_bars(
        bars,
        timeframe,
        time_column="time_utc",
        clock_label="UTC",
        outlier_threshold=formats.validation.outlier_threshold,
        initial_flags=read_flags,
    )

    parameters = {
        "method": PIPELINE_METHOD,
        "format_name": format_name,
        "format": fmt.model_dump(),
        "server_clock": clock.spec,
        "outlier_threshold": formats.validation.outlier_threshold,
        "timeframe": timeframe,
    }
    if exclusion is not None:                 # only then: an uncut dataset keeps its id
        parameters["exclude_before_server_time"] = f"{exclude_before:%Y-%m-%d %H:%M:%S}"
    dataset_id = f"{instrument}_{timeframe}_{raw_hash_before[:10]}_{_short_hash(parameters)[:8]}"

    output = pd.DataFrame(
        {
            "source_line": bars["source_line"],
            "time_server": bars["time_server"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "time_utc": _iso_utc(bars["time_utc"]),
            "open": bars["open"],
            "high": bars["high"],
            "low": bars["low"],
            "close": bars["close"],
            "tick_volume": bars["tick_volume"],
            "volume": bars["volume"],
            "spread": bars["spread"],
            "flags": report.flag_column(),
        }
    )
    processed_path = Path(data_root) / "processed" / f"{dataset_id}.csv"
    processed_hash = _write_once(processed_path, output.to_csv(index=False, lineterminator="\n").encode("utf-8"))

    manifest_dir = Path(data_root) / "manifests"
    report_dict = report.to_dict()
    _write_once(manifest_dir / f"{dataset_id}.validation.json", json.dumps(report_dict, indent=2).encode())

    unresolved = int(ambiguous.sum() + nonexistent.sum())
    manifest = {
        "dataset_id": dataset_id,
        "kind": "base",
        "instrument": instrument,
        "timeframe": timeframe,
        "source": {
            "raw_file": str(raw_path.relative_to(Path(data_root).resolve())),
            "sha256": raw_hash_before,
            "encoding": bars.attrs.get("encoding"),
            "format_verified": fmt.verified,
        },
        "processing": {
            "method": PIPELINE_METHOD,
            "description": "read every row; convert server time to UTC; validate; flag problems; keep all rows",
            "parameters": parameters,
            "software": _software(),
        },
        "timezone": {
            "server_clock": clock.spec,
            "source_of_clock_setting": sessions.broker_timezone_source,
            "rows_without_utc_time": unresolved,
            "note": "Internal timestamps are UTC. Original server timestamps are kept in column time_server.",
        },
        "records": {
            "total": int(len(output)),
            "rows_with_errors": report_dict["rows_with_errors"],
            "flag_counts": {issue["check"]: issue["count"] for issue in report_dict["issues"]},
            "excluded": exclusion if exclusion is not None
            else "none - every raw row is present; problem rows are flagged in the 'flags' column",
        },
        "validation_report": f"{dataset_id}.validation.json",
        "result": {"path": str(processed_path.relative_to(Path(data_root))), "sha256": processed_hash},
    }

    resampled: list[dict[str, Any]] = []
    for target in resample_to:
        boundary_clock = clock if resample_boundary == "server" else None
        candles, info = resample_bars(bars, report.error_mask(), timeframe, target, boundary_clock)
        child_id = f"{dataset_id}__{target}_{resample_boundary}"
        candles_out = candles.copy()
        candles_out["time_utc"] = _iso_utc(candles_out["time_utc"])
        child_path = Path(data_root) / "processed" / f"{child_id}.csv"
        child_hash = _write_once(child_path, candles_out.to_csv(index=False, lineterminator="\n").encode("utf-8"))
        child_manifest = {
            "dataset_id": child_id,
            "kind": "resampled",
            "instrument": instrument,
            "timeframe": target,
            "parent_dataset_id": dataset_id,
            "parent_sha256": processed_hash,
            "source_raw_sha256": raw_hash_before,
            "processing": {"method": f"{PIPELINE_METHOD}+resample", "details": info, "software": _software()},
            "result": {"path": str(child_path.relative_to(Path(data_root))), "sha256": child_hash},
        }
        child_manifest_path = manifest_dir / f"{child_id}.json"
        _write_once(child_manifest_path, json.dumps(child_manifest, indent=2, sort_keys=True).encode())
        resampled.append({"dataset_id": child_id, "path": child_path, "manifest": child_manifest_path, **info})
    manifest["derived_datasets"] = [r["dataset_id"] for r in resampled]

    if sha256_file(raw_path) != raw_hash_before:
        raise RawDataError(f"raw file {raw_path} changed during processing; results discarded")

    # The manifest's processing date is part of the record, so a re-run keeps the first manifest.
    manifest_path = manifest_dir / f"{dataset_id}.json"
    if not manifest_path.exists():
        manifest["processed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return ProcessResult(dataset_id, processed_path, manifest_path, report, resampled)
