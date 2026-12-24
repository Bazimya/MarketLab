"""Find a processed dataset for research, and check it against its manifest before use.

A dataset is named by its id (as printed by `data process`) or by the path of its CSV in
data/processed/. Research never uses a dataset without its manifest. The file's SHA-256 must
match the hash the manifest recorded, so a changed or swapped file is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from marketlab.backtest.runner import ERROR_CHECKS, load_processed_dataset
from marketlab.data.raw_store import sha256_file


class ResearchDatasetError(Exception):
    """The dataset can't be used for research (missing, changed, wrong kind)."""


@dataclass
class ResearchDataset:
    dataset_id: str
    path: Path
    sha256: str
    instrument: str
    timeframe: str
    manifest: dict[str, Any]
    bars: pd.DataFrame
    data_info: dict[str, Any]


def load_research_dataset(ref: str, data_root: Path, exclude_error_rows: bool = False) -> ResearchDataset:
    data_root = Path(data_root)
    candidate = Path(ref)
    dataset_id = candidate.stem if candidate.suffix == ".csv" else ref
    manifest_path = data_root / "manifests" / f"{dataset_id}.json"
    if not manifest_path.exists():
        raise ResearchDatasetError(
            f"no manifest for dataset '{dataset_id}' in {manifest_path.parent}. Use a dataset id printed by "
            "'python -m marketlab data process', or its CSV in data/processed/."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("kind") != "base":
        raise ResearchDatasetError(
            f"dataset '{dataset_id}' is a {manifest.get('kind')} dataset. Validation currently accepts only datasets "
            "processed directly from an export, at the strategy's timeframe (resampled candles need an agreed "
            "policy for incomplete candles first)."
        )
    path = data_root / manifest["result"]["path"]
    if not path.exists():
        raise ResearchDatasetError(f"the dataset file {path} named in the manifest is missing")
    digest = sha256_file(path)
    if digest != manifest["result"]["sha256"]:
        raise ResearchDatasetError(f"{path} does not match its manifest hash: the file changed after processing")
    bars, info = load_processed_dataset(path, exclude_error_rows=exclude_error_rows)
    unresolved = int(bars["time_utc"].isna().sum())
    if unresolved:
        raise ResearchDatasetError(f"{unresolved} rows have no UTC time (DST gaps or overlaps). Investigate them first.")
    data_info = {
        **info,
        "manifest": manifest_path.name,
        "source_raw_sha256": manifest["source"]["sha256"],
        "format_verified": manifest["source"].get("format_verified"),
        "server_clock": manifest["timezone"]["server_clock"],
    }
    return ResearchDataset(dataset_id, path, digest, manifest["instrument"], manifest["timeframe"], manifest, bars, data_info)


# --- dataset overview for people (the dashboard's Datasets page) ----------------------------------------------


@dataclass
class DatasetCoverage:
    first_bar_utc: Optional[pd.Timestamp]
    last_bar_utc: Optional[pd.Timestamp]
    candles: int
    error_rows: int
    warning_rows: int
    rows_without_utc: int


def dataset_coverage(dataset_id: str, data_root: Path) -> DatasetCoverage:
    """Date coverage and row counts, read from the processed file (no recalculation of prices)."""
    manifest = json.loads((Path(data_root) / "manifests" / f"{dataset_id}.json").read_text(encoding="utf-8"))
    path = Path(data_root) / manifest["result"]["path"]
    if not path.exists():
        raise ResearchDatasetError(f"the data file for '{dataset_id}' is not on this machine (only its record is)")
    frame = pd.read_csv(path, usecols=["time_utc", "flags"], keep_default_na=False, na_values=[""],
                        dtype={"flags": "string"})
    times = pd.to_datetime(frame["time_utc"], utc=True, errors="coerce")
    flags = frame["flags"].fillna("").astype(str)
    is_error = flags.map(lambda f: any(n in ERROR_CHECKS for n in f.split(";") if n))
    return DatasetCoverage(
        first_bar_utc=times.min() if times.notna().any() else None,
        last_bar_utc=times.max() if times.notna().any() else None,
        candles=int(len(frame)), error_rows=int(is_error.sum()),
        warning_rows=int((flags.ne("") & ~is_error).sum()), rows_without_utc=int(times.isna().sum()),
    )


def load_price_bars(dataset_id: str, data_root: Path, start: Optional[pd.Timestamp] = None,
                    end: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """The dataset's bars (UTC) between start and end, for charts. Flags are kept so errors can be shown."""
    manifest = json.loads((Path(data_root) / "manifests" / f"{dataset_id}.json").read_text(encoding="utf-8"))
    frame = pd.read_csv(Path(data_root) / manifest["result"]["path"], keep_default_na=False, na_values=[""],
                        dtype={"flags": "string"})
    frame["time_utc"] = pd.to_datetime(frame["time_utc"], utc=True, errors="coerce")
    if start is not None:
        frame = frame[frame["time_utc"] >= start]
    if end is not None:
        frame = frame[frame["time_utc"] < end]
    return frame.reset_index(drop=True)


@dataclass
class SuitabilityCheck:
    check: str
    status: str      # "ok", "warning" or "blocked"
    detail: str


def suitability(manifest: dict[str, Any], coverage: Optional[DatasetCoverage], strategy_timeframe: str,
                periods: Any) -> list[SuitabilityCheck]:
    """Can this dataset be used for a backtest of a strategy on this timeframe? Plain-language checks."""
    checks: list[SuitabilityCheck] = []
    add = lambda c, s, d: checks.append(SuitabilityCheck(c, s, d))  # noqa: E731
    if manifest.get("kind") != "base":
        add("Dataset type", "blocked", "resampled datasets can't be tested yet (incomplete-candle policy not agreed)")
    else:
        add("Dataset type", "ok", "processed directly from an export")
    if manifest.get("timeframe") == strategy_timeframe:
        add("Bar size", "ok", f"{strategy_timeframe}, as the strategy needs")
    else:
        add("Bar size", "blocked", f"the strategy needs {strategy_timeframe} bars; this dataset is {manifest.get('timeframe')}")
    if coverage is None:
        add("Data file", "blocked", "only the dataset's record is here, not its prices")
        return checks
    if coverage.rows_without_utc:
        add("UTC times", "blocked", f"{coverage.rows_without_utc} rows have no UTC time (clock change gaps); investigate")
    else:
        add("UTC times", "ok", "every row has a UTC time")
    if coverage.error_rows:
        add("Data errors", "warning", f"{coverage.error_rows} rows are flagged as errors; a run must leave them out "
                                      "explicitly, and that is recorded")
    else:
        add("Data errors", "ok", "no rows flagged as errors")
    if coverage.warning_rows:
        add("Warnings", "ok", f"{coverage.warning_rows} rows carry warnings (kept as they are; see the quality report)")
    if not manifest.get("source", {}).get("format_verified"):
        add("File layout", "warning", "the import layout is not marked as verified against your terminal")
    first = coverage.first_bar_utc.date() if coverage.first_bar_utc is not None else None
    last = coverage.last_bar_utc.date() if coverage.last_bar_utc is not None else None
    for name in ("development", "validation"):
        period = getattr(periods, name, None)
        if period is None or not period.is_set() or first is None:
            continue
        if first <= period.start and last >= period.end:
            add(f"{name.capitalize()} period", "ok", f"fully covered ({period.start} to {period.end})")
        elif last < period.start or first > period.end:
            add(f"{name.capitalize()} period", "warning", f"not covered ({period.start} to {period.end})")
        else:
            add(f"{name.capitalize()} period", "warning", f"only partly covered ({period.start} to {period.end})")
    holdout = getattr(periods, "holdout", None)
    if holdout is not None and holdout.is_set() and first is not None and holdout.overlaps(first, last):
        add("Final holdout", "ok", f"bars from {holdout.start} to {holdout.end} are protected and never used by "
                                   "ordinary tests")
    return checks
