"""Find a processed dataset for research, and check it against its manifest before use.

A dataset is named by its id (as printed by `data process`) or by the path of its CSV in
data/processed/. Research never uses a dataset without its manifest. The file's SHA-256 must
match the hash the manifest recorded, so a changed or swapped file is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from marketlab.backtest.runner import load_processed_dataset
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
