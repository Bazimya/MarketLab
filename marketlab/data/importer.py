"""Guided import of a bar file (the dashboard's "Import data" workflow).

It wraps the existing, tested pipeline and adds only what a person needs to import a file safely:

1. `sniff()`        read the first lines, find the delimiter and the header, suggest a column mapping
                    and a timestamp format (nothing is saved yet);
2. `build_format()` turn the confirmed mapping into a CsvFormat (the same model config/data_formats.yaml uses);
3. `preview()`      parse the first rows with that format, so the person can check prices and times;
4. `run_import()`   store the original file read-only (never replaced), validate it, convert it to UTC
                    with the chosen server timezone, write the dataset and manifest, and append one line
                    to the import history, whether it worked or failed.

The format and timezone used are recorded in the dataset's manifest, so every import is reproducible.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from marketlab.config import SessionsConfig
from marketlab.data.formats import BarColumns, CsvFormat, DataFormatsConfig, timeframe_delta
from marketlab.data.pipeline import ProcessResult, process_raw_file, validate_raw_file
from marketlab.data.raw_store import import_raw_file, raw_dir, sha256_file
from marketlab.data.reader import normalize_header, read_bars
from marketlab.data.validation import ValidationReport
from marketlab.timeutils import parse_server_timezone

ALLOWED_SUFFIXES = {".csv", ".txt"}
HISTORY_FILE = "import_history.jsonl"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
DELIMITERS = {"\t": "tab", ",": "comma", ";": "semicolon", "|": "pipe"}

# Timestamp layouts tried, in order. Day/month orders that can't be told apart are reported, never guessed.
DATETIME_FORMATS = [
    "%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y%m%d %H%M%S", "%Y%m%d %H:%M:%S", "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
]

# Header names (after normalising) that usually mean each field.
_SYNONYMS = {
    "date": ["DATE", "DAY"],
    "time": ["TIME", "HOUR"],
    "datetime": ["DATETIME", "TIMESTAMP", "DATE_TIME", "GMT TIME", "LOCAL TIME", "TIME (UTC)"],
    "open": ["OPEN", "O", "OPEN PRICE"],
    "high": ["HIGH", "H", "HIGH PRICE"],
    "low": ["LOW", "L", "LOW PRICE"],
    "close": ["CLOSE", "C", "CLOSE PRICE"],
    "tick_volume": ["TICKVOL", "TICK VOLUME", "TICK_VOLUME", "TICKVOLUME"],
    "volume": ["VOL", "VOLUME", "REAL VOLUME"],
    "spread": ["SPREAD"],
}


class ImportProblem(ValueError):
    """The file can't be imported as chosen. The message says why, in plain words."""


# --- file names ----------------------------------------------------------------------------------------


def safe_file_name(name: str) -> str:
    """Keep only the base name, with plain characters (no folders, no hidden files).

    .csv and .txt are kept. MT5 also writes exports with no extension at all (for example
    'XAUUSD.m_M15_202209200100_202612232045'): such names are kept as they are. Any other real
    extension (.xlsx, .py, ...) is refused.
    """
    base = Path(name.replace("\\", "/")).name
    stem, suffix = os.path.splitext(base)
    if suffix and not re.fullmatch(r"\.[A-Za-z][A-Za-z0-9]{0,4}", suffix):
        stem, suffix = base, ""          # '.m_M15_2022...' is part of the name, not an extension
    suffix = suffix.lower()
    if suffix and suffix not in ALLOWED_SUFFIXES:
        raise ImportProblem(f"only {', '.join(sorted(ALLOWED_SUFFIXES))} files, or MT5 exports with no extension, "
                            "can be imported")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "export"
    return stem + suffix


def guess_timeframe(name: str) -> Optional[str]:
    """MT5 names exports like XAUUSD_M15_202401020000_202412312345.csv."""
    match = re.search(r"(?:^|[_\-. ])(M1|M5|M15|M30|H1|H4|D1)(?=$|[_\-. ])", name.upper())
    return match.group(1) if match else None


def guess_instrument(name: str, instruments: list[str]) -> Optional[str]:
    upper = name.upper()
    return next((s for s in instruments if upper.startswith(s.upper())), None)


# --- step 1: sniff -------------------------------------------------------------------------------------------


@dataclass
class FileSniff:
    encoding: str
    delimiter: str
    columns: list[str]                       # normalised header names, in file order
    sample: pd.DataFrame                     # first rows as text
    mapping: dict[str, Optional[str]]        # suggested field -> column
    datetime_formats: list[str]              # formats that read every sample timestamp
    decimal: str = "."
    notes: list[str] = field(default_factory=list)


def _decode(content: bytes) -> tuple[str, str]:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16"), "utf-16"
    if content.startswith(b"\xef\xbb\xbf"):
        return content[3:].decode("utf-8", errors="strict"), "utf-8-sig"
    if b"\x00" in content[:4096]:
        raise ImportProblem("this looks like a binary file, not a text export")
    try:
        return content.decode("utf-8"), "utf-8"
    except UnicodeDecodeError as exc:
        raise ImportProblem("the file is not readable text (expected UTF-8 or UTF-16, as MT5 writes)") from exc


def _timestamp_text(sample: pd.DataFrame, mapping: dict[str, Optional[str]]) -> Optional[pd.Series]:
    if mapping.get("datetime"):
        return sample[mapping["datetime"]].str.strip()
    if mapping.get("date"):
        text = sample[mapping["date"]].str.strip()
        if mapping.get("time"):
            text = text + " " + sample[mapping["time"]].str.strip()
        return text
    return None


def matching_datetime_formats(values: pd.Series) -> list[str]:
    values = values[values.ne("")]
    if values.empty:
        return []
    ok = []
    for fmt in DATETIME_FORMATS:
        parsed = pd.to_datetime(values, format=fmt, errors="coerce")
        if parsed.notna().all():
            ok.append(fmt)
    return ok


def sniff(content: bytes, max_rows: int = 50) -> FileSniff:
    if not content:
        raise ImportProblem("the file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ImportProblem(f"the file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    text, encoding = _decode(content[: 512 * 1024] if not content.startswith((b"\xff\xfe", b"\xfe\xff")) else content)
    lines = [line for line in text.splitlines() if line.strip()][: max_rows + 1]
    if len(lines) < 2:
        raise ImportProblem("the file needs a header line and at least one row of prices")
    header = lines[0]
    delimiter = max(DELIMITERS, key=lambda d: header.count(d))
    if header.count(delimiter) == 0:
        raise ImportProblem("no column separator (tab, comma, semicolon or pipe) found in the first line")
    columns = [normalize_header(c) for c in header.split(delimiter)]
    if len(set(columns)) != len(columns):
        raise ImportProblem("the header has two columns with the same name")
    rows = [line.split(delimiter) for line in lines[1:]]
    width = len(columns)
    sample = pd.DataFrame([(r + [""] * width)[:width] for r in rows], columns=columns)

    mapping: dict[str, Optional[str]] = {}
    for fieldname, names in _SYNONYMS.items():
        mapping[fieldname] = next((c for c in columns if c in names), None)
    if mapping["datetime"] and mapping["date"]:
        mapping["datetime"] = None
    if mapping["date"] is None and mapping["datetime"] is None and mapping["time"]:
        mapping["datetime"], mapping["time"] = mapping["time"], None   # a single 'Time' column with date and time

    notes = []
    decimal = "."
    if delimiter != "," and mapping["close"] and sample[mapping["close"]].str.contains(",", regex=False).any():
        decimal = ","
        notes.append("prices use a comma as the decimal mark")
    stamps = _timestamp_text(sample, mapping)
    formats = matching_datetime_formats(stamps) if stamps is not None else []
    if any(f.startswith("%d") for f in formats) and any(f.startswith("%m") for f in formats):
        notes.append("the dates could be day/month or month/day: choose the right order")
    return FileSniff(encoding, delimiter, columns, sample, mapping, formats, decimal, notes)


# --- step 2: format --------------------------------------------------------------------------------------------


def build_format(sniffed: FileSniff, mapping: dict[str, Optional[str]], datetime_format: str,
                 decimal: Optional[str] = None) -> CsvFormat:
    """The confirmed mapping as a CsvFormat. Raises ImportProblem with every missing piece."""
    missing = [f for f in ("open", "high", "low", "close") if not mapping.get(f)]
    if not (mapping.get("datetime") or mapping.get("date")):
        missing.insert(0, "date (or date-and-time)")
    if missing:
        raise ImportProblem("choose a column for: " + ", ".join(missing))
    chosen = [c for c in mapping.values() if c]
    if len(chosen) != len(set(chosen)):
        raise ImportProblem("one column is chosen for two different fields")
    if not datetime_format:
        raise ImportProblem("choose the timestamp format")
    layout = ({"datetime_column": mapping["datetime"]} if mapping.get("datetime")
              else {"date_column": mapping["date"], "time_column": mapping.get("time")})
    try:
        return CsvFormat(
            description="chosen in the dashboard import", verified=False, delimiter=sniffed.delimiter,
            decimal=decimal or sniffed.decimal, datetime_format=datetime_format, **layout,
            columns=BarColumns(open=mapping["open"], high=mapping["high"], low=mapping["low"], close=mapping["close"],
                               tick_volume=mapping.get("tick_volume"), volume=mapping.get("volume"),
                               spread=mapping.get("spread")),
        )
    except ValueError as exc:
        raise ImportProblem(str(exc)) from exc


def format_name_for(fmt: CsvFormat, known: DataFormatsConfig) -> tuple[str, bool]:
    """(name, verified) of a configured format with the same layout, else a stable 'custom_…' name."""
    def layout(f: CsvFormat) -> dict[str, Any]:
        return f.model_dump(exclude={"description", "verified"})

    for name, existing in known.formats.items():
        if layout(existing) == layout(fmt):
            return name, existing.verified
    digest = hashlib.sha256(json.dumps(layout(fmt), sort_keys=True).encode()).hexdigest()[:8]
    return f"custom_{digest}", False


# --- step 3: preview -----------------------------------------------------------------------------------------------


def preview(content: bytes, fmt: CsvFormat, rows: int = 20) -> pd.DataFrame:
    """The first rows exactly as the importer will read them (server time, before UTC conversion)."""
    text, _ = _decode(content[: 256 * 1024] if not content.startswith((b"\xff\xfe", b"\xfe\xff")) else content)
    head = "\n".join(text.splitlines()[: rows + 1]) + "\n"
    with tempfile.TemporaryDirectory(prefix="marketlab-preview-") as folder:
        path = Path(folder) / "preview.csv"
        path.write_text(head, encoding="utf-8")
        try:
            bars, flags = read_bars(path, fmt)
        except Exception as exc:
            raise ImportProblem(str(exc).replace(str(path), "the file")) from exc
    shown = bars.drop(columns=["source_line"]).rename(columns={"time_server": "time (server)"})
    problems = [name for name, mask in flags.items() if mask.any()]
    shown.attrs["problems"] = problems
    return shown


def check(content: bytes, fmt: CsvFormat, timeframe: str, formats: DataFormatsConfig) -> ValidationReport:
    """Validate the whole file with the chosen layout, in server time, WITHOUT storing anything."""
    timeframe_delta(timeframe)
    name, verified = format_name_for(fmt, formats)
    known = dict(formats.formats)
    if name not in known:
        known[name] = fmt.model_copy(update={"verified": verified})
    run_formats = DataFormatsConfig(formats=known, validation=formats.validation)
    with tempfile.TemporaryDirectory(prefix="marketlab-preview-") as folder:
        path = Path(folder) / "upload"
        path.write_bytes(content)
        try:
            return validate_raw_file(path, timeframe, name, run_formats)
        except Exception as exc:
            raise ImportProblem(str(exc).replace(str(path), "the file")) from exc


# --- step 4: import --------------------------------------------------------------------------------------------------


@dataclass
class ImportOutcome:
    file_name: str
    sha256: str
    already_present: bool
    report: ValidationReport
    result: ProcessResult
    format_name: str
    timezone: str


def _store_upload(file_name: str, content: bytes, instrument: str, data_root: Path) -> tuple[Path, str, bool]:
    """Save the upload into data/raw/<instrument>/ read-only. A different file with the same name is kept
    under a new name (with part of its hash), so nothing is ever replaced."""
    name = safe_file_name(file_name)
    digest = hashlib.sha256(content).hexdigest()
    existing = raw_dir(data_root, instrument) / name
    if existing.exists() and sha256_file(existing) != digest:
        stem, suffix = os.path.splitext(name) if Path(name).suffix.lower() in ALLOWED_SUFFIXES else (name, "")
        name = f"{stem}__{digest[:8]}{suffix}"
    with tempfile.TemporaryDirectory(prefix="marketlab-upload-") as folder:
        temp = Path(folder) / name
        temp.write_bytes(content)
        raw = import_raw_file(temp, instrument, data_root)
    return raw.path, raw.sha256, raw.already_present


def _clean(message: str, data_root: Path) -> str:
    """Error text without server folder names."""
    for root in {str(Path(data_root).resolve()), str(Path(data_root))}:
        message = message.replace(root + os.sep, "").replace(root, "data folder")
    return re.sub(r"/(?:private/)?(?:var|tmp)/[^\s'\"]*marketlab-(?:upload|preview)-[^/\s'\"]*/", "", message)


def append_history(data_root: Path, entry: dict[str, Any]) -> None:
    path = Path(data_root) / HISTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True, default=str) + "\n")


def read_history(data_root: Path) -> list[dict[str, Any]]:
    """Every import attempt, newest first. A damaged line is shown as such, never dropped."""
    path = Path(data_root) / HISTORY_FILE
    if not path.exists():
        return []
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            entries.append({"status": "unreadable history line", "line": number})
    return list(reversed(entries))


def run_import(
    *, file_name: str, content: bytes, instrument: str, timeframe: str, server_timezone: str, fmt: CsvFormat,
    formats: DataFormatsConfig, sessions: SessionsConfig, data_root: Path, user: str = "owner",
) -> ImportOutcome:
    """Store, validate and process one file. Every attempt, including a failed one, goes into the history."""
    entry: dict[str, Any] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "user": user,
                             "file_name": file_name, "instrument": instrument, "timeframe": timeframe,
                             "server_timezone": server_timezone}
    try:
        timeframe_delta(timeframe)
        try:
            clock = parse_server_timezone(server_timezone)
        except ValueError as exc:
            raise ImportProblem(str(exc)) from exc
        format_name, verified = format_name_for(fmt, formats)
        entry["format"] = format_name
        known = dict(formats.formats)
        if format_name not in known:     # a configured layout is used exactly as configured (same dataset id)
            known[format_name] = fmt.model_copy(update={"verified": verified})
        run_formats = DataFormatsConfig(formats=known, validation=formats.validation)
        chosen_sessions = sessions.model_copy(update={
            "broker_server_timezone": clock.spec,
            "broker_timezone_source": ("configured broker server timezone (config/sessions.yaml)"
                                       if clock.spec == sessions.broker_server_timezone
                                       else "chosen by the user at import (dashboard)"),
        })
        raw_path, digest, already = _store_upload(file_name, content, instrument, data_root)
        entry.update(stored_as=raw_path.name, sha256=digest, already_present=already)
        report = validate_raw_file(raw_path, timeframe, format_name, run_formats)
        result = process_raw_file(raw_path, instrument=instrument, timeframe=timeframe, format_name=format_name,
                                  formats=run_formats, sessions=chosen_sessions, data_root=data_root)
    except Exception as exc:
        entry.update(status="failed", message=_clean(str(exc), data_root))
        append_history(data_root, entry)
        if isinstance(exc, ImportProblem):
            raise
        raise ImportProblem(entry["message"]) from exc
    entry.update(status="imported", dataset_id=result.dataset_id, rows=report.row_count,
                 rows_with_errors=int(report.error_mask().sum()),
                 issues={i.check: i.count for i in result.report.issues},
                 first_bar=report.first_time, last_bar=report.last_time)
    append_history(data_root, entry)
    return ImportOutcome(raw_path.name, digest, already, result.report, result, format_name, clock.spec)
