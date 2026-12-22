"""The raw-data store: original files, copied once and never changed (CLAUDE.md Rule 1).

`import_raw_file()` copies an exported file into data/raw/<INSTRUMENT>/, checks the
copy is byte-for-byte identical (SHA-256 hash), makes it read-only, and writes a small
import record to data/manifests/raw/. Importing the same file again does nothing.
Importing a *different* file under an existing name is refused, so an original can
never be silently replaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from marketlab.config import PROJECT_ROOT

DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"


class RawDataError(Exception):
    """A raw-data rule would be broken (overwrite, modification, or file outside the store)."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class RawFile:
    path: Path
    sha256: str
    already_present: bool


def raw_dir(data_root: Path, instrument: str) -> Path:
    return Path(data_root) / "raw" / instrument


def import_raw_file(source: Path, instrument: str, data_root: Path = DEFAULT_DATA_ROOT) -> RawFile:
    source = Path(source).resolve()
    if not source.is_file():
        raise RawDataError(f"file not found: {source}")
    source_hash = sha256_file(source)
    destination = raw_dir(data_root, instrument) / source.name

    if destination.exists():
        existing = sha256_file(destination)
        if existing == source_hash:
            return RawFile(destination, existing, already_present=True)
        raise RawDataError(
            f"{destination} already exists with different content. Raw files are never replaced; "
            "rename the new export (e.g. add its date range) and import it again."
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    copied = sha256_file(destination)
    if copied != source_hash:
        destination.unlink()
        raise RawDataError(f"copy of {source.name} doesn't match the original; import aborted")
    os.chmod(destination, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # read-only

    record_dir = Path(data_root) / "manifests" / "raw"
    record_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "raw_file": str(destination.relative_to(Path(data_root))),
        "sha256": copied,
        "size_bytes": destination.stat().st_size,
        "instrument": instrument,
        "original_path": str(source),
        "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (record_dir / f"{instrument}__{source.name}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return RawFile(destination, copied, already_present=False)


def ensure_in_raw_store(path: Path, data_root: Path) -> Path:
    """Refuse to process a file that wasn't imported into data/raw/ first."""
    path = Path(path).resolve()
    root = (Path(data_root) / "raw").resolve()
    if root not in path.parents:
        raise RawDataError(f"{path} is not inside {root}. Import it first (python -m marketlab data import).")
    if not path.is_file():
        raise RawDataError(f"raw file not found: {path}")
    return path
