"""The experiment registry: a SQLite database that records every research experiment.

What this file does
-------------------
It creates and uses db/marketlab.sqlite, which has these tables:

- experiments              one row per experiment, with every field CLAUDE.md Rule 9 requires
- criteria_changes         every change to the acceptance criteria (Rule 10)
- holdout_events           every access to, or contamination of, the final holdout (Rule 8)
- strategy_versions        every experimental version of an approved strategy: what changed, why, on what evidence
- strategy_version_events  what happened to each version afterwards (validated, owner decisions)
- proposal_events          the owner's dismissals (and reopenings) of improvement ideas

The protection lives INSIDE the database, as triggers (small rules SQLite runs
automatically), not just in this Python code:

- rows can never be deleted from any table, so poor results can't vanish;
- a finished experiment (completed / failed / abandoned) can never be edited;
- criteria changes, holdout events, strategy versions and their events can never be edited.

So even someone typing raw SQL by hand can't quietly rewrite the research history.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from marketlab.config import PROJECT_ROOT

DEFAULT_DB_PATH = PROJECT_ROOT / "db" / "marketlab.sqlite"
SCHEMA_VERSION = 1

STATUSES = ("planned", "running", "completed", "failed", "abandoned")
FINAL_STATUSES = ("completed", "failed", "abandoned")
VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE", "INVALID")
HOLDOUT_EVENT_TYPES = ("accessed", "contaminated")
CHANGE_TYPES = ("skip_condition", "parameters")
VERSION_EVENTS = ("validated", "approved", "rejected", "keep_researching")
PROPOSAL_EVENTS = ("dismissed", "reopened")

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS schema_info (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id      TEXT PRIMARY KEY,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    strategy_name      TEXT NOT NULL,
    strategy_version   TEXT NOT NULL,
    dataset_id         TEXT NOT NULL,
    dataset_hash       TEXT NOT NULL,
    config_hash        TEXT NOT NULL,
    git_commit         TEXT,
    git_dirty          INTEGER,
    date_range_start   TEXT NOT NULL,
    date_range_end     TEXT NOT NULL,
    timeframes         TEXT NOT NULL,
    cost_assumptions   TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN {STATUSES}),
    trade_count        INTEGER CHECK (trade_count IS NULL OR trade_count >= 0),
    metrics            TEXT,
    validation_status  TEXT,
    verdict            TEXT CHECK (verdict IS NULL OR verdict IN {VERDICTS}),
    notes              TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS criteria_changes (
    change_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    changed_at             TEXT NOT NULL,
    previous_criteria      TEXT NOT NULL,
    new_criteria           TEXT NOT NULL,
    reason                 TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    related_experiment_id  TEXT REFERENCES experiments(experiment_id)
);

CREATE TABLE IF NOT EXISTS holdout_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at    TEXT NOT NULL,
    event_type     TEXT NOT NULL CHECK (event_type IN {HOLDOUT_EVENT_TYPES}),
    holdout_start  TEXT NOT NULL,
    holdout_end    TEXT NOT NULL,
    reason         TEXT NOT NULL CHECK (length(trim(reason)) > 0)
);

CREATE TABLE IF NOT EXISTS strategy_versions (
    version_id     TEXT PRIMARY KEY,
    created_at     TEXT NOT NULL,
    base_name      TEXT NOT NULL,
    base_version   TEXT NOT NULL,
    version        TEXT NOT NULL,
    label          TEXT NOT NULL CHECK (length(trim(label)) > 0),
    change_type    TEXT NOT NULL CHECK (change_type IN {CHANGE_TYPES}),
    change         TEXT NOT NULL,
    reason         TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    evidence       TEXT NOT NULL,
    UNIQUE (base_name, version)
);

CREATE TABLE IF NOT EXISTS strategy_version_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id     TEXT NOT NULL REFERENCES strategy_versions(version_id),
    occurred_at    TEXT NOT NULL,
    event          TEXT NOT NULL CHECK (event IN {VERSION_EVENTS}),
    note           TEXT NOT NULL DEFAULT '',
    experiment_id  TEXT REFERENCES experiments(experiment_id)
);

CREATE TABLE IF NOT EXISTS proposal_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_key  TEXT NOT NULL,
    base_name     TEXT NOT NULL,
    occurred_at   TEXT NOT NULL,
    event         TEXT NOT NULL CHECK (event IN {PROPOSAL_EVENTS}),
    note          TEXT NOT NULL CHECK (length(trim(note)) > 0)
);

CREATE TRIGGER IF NOT EXISTS experiments_no_delete
BEFORE DELETE ON experiments
BEGIN
    SELECT RAISE(ABORT, 'experiments are never deleted (CLAUDE.md Rule 9); mark it abandoned instead');
END;

CREATE TRIGGER IF NOT EXISTS experiments_final_is_frozen
BEFORE UPDATE ON experiments
WHEN OLD.status IN {FINAL_STATUSES}
BEGIN
    SELECT RAISE(ABORT, 'a finished experiment cannot be changed; record a new experiment instead');
END;

CREATE TRIGGER IF NOT EXISTS criteria_changes_no_delete
BEFORE DELETE ON criteria_changes
BEGIN
    SELECT RAISE(ABORT, 'criteria changes are permanent history (CLAUDE.md Rule 10)');
END;

CREATE TRIGGER IF NOT EXISTS criteria_changes_no_update
BEFORE UPDATE ON criteria_changes
BEGIN
    SELECT RAISE(ABORT, 'criteria changes are permanent history (CLAUDE.md Rule 10)');
END;

CREATE TRIGGER IF NOT EXISTS holdout_events_no_delete
BEFORE DELETE ON holdout_events
BEGIN
    SELECT RAISE(ABORT, 'holdout events are permanent history (CLAUDE.md Rule 8)');
END;

CREATE TRIGGER IF NOT EXISTS holdout_events_no_update
BEFORE UPDATE ON holdout_events
BEGIN
    SELECT RAISE(ABORT, 'holdout events are permanent history (CLAUDE.md Rule 8)');
END;

CREATE TRIGGER IF NOT EXISTS proposal_events_no_delete
BEFORE DELETE ON proposal_events
BEGIN
    SELECT RAISE(ABORT, 'proposal decisions are permanent history');
END;

CREATE TRIGGER IF NOT EXISTS proposal_events_no_update
BEFORE UPDATE ON proposal_events
BEGIN
    SELECT RAISE(ABORT, 'proposal decisions are permanent history');
END;

CREATE TRIGGER IF NOT EXISTS strategy_versions_no_delete
BEFORE DELETE ON strategy_versions
BEGIN
    SELECT RAISE(ABORT, 'strategy versions are permanent history; record a newer version instead');
END;

CREATE TRIGGER IF NOT EXISTS strategy_versions_no_update
BEFORE UPDATE ON strategy_versions
BEGIN
    SELECT RAISE(ABORT, 'a strategy version can never be changed; record a newer version instead');
END;

CREATE TRIGGER IF NOT EXISTS strategy_version_events_no_delete
BEFORE DELETE ON strategy_version_events
BEGIN
    SELECT RAISE(ABORT, 'strategy version events are permanent history');
END;

CREATE TRIGGER IF NOT EXISTS strategy_version_events_no_update
BEFORE UPDATE ON strategy_version_events
BEGIN
    SELECT RAISE(ABORT, 'strategy version events are permanent history');
END;
"""


class RegistryError(Exception):
    """An experiment-registry operation was refused or failed."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_state(repo_dir: Path = PROJECT_ROOT) -> tuple[Optional[str], Optional[bool]]:
    """Return (commit hash, has uncommitted changes) or (None, None) if git is unavailable.

    A commit hash alone is misleading if the code had uncommitted edits, so both are recorded.
    """
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_dir, capture_output=True, text=True, timeout=10
        )
        if commit.returncode != 0:
            return _deployed_revision(repo_dir)
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_dir, capture_output=True, text=True, timeout=10
        )
        dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
        return commit.stdout.strip(), dirty
    except (OSError, subprocess.TimeoutExpired):
        return _deployed_revision(repo_dir)


def _deployed_revision(repo_dir: Path) -> tuple[Optional[str], Optional[bool]]:
    """On the server there is no git: deploy/deploy_dashboard.sh writes the commit to a REVISION file.

    'abc1234-uncommitted' means the deployed files had uncommitted changes, so it is recorded as dirty.
    """
    path = Path(repo_dir) / "REVISION"
    if not path.is_file():
        return None, None
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return None, None
    if text.endswith("-uncommitted"):
        return text[: -len("-uncommitted")], True
    return text, False


class ExperimentRegistry:
    """Read and write the experiment database. Creating it also creates the file and tables."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO schema_info (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:  # commits on success, rolls back on error
                yield conn
        except sqlite3.DatabaseError as exc:
            raise RegistryError(str(exc)) from exc
        finally:
            conn.close()

    # -- experiments ---------------------------------------------------------

    def start_experiment(
        self,
        *,
        strategy_name: str,
        strategy_version: str,
        dataset_id: str,
        dataset_hash: str,
        config_hash: str,
        date_range_start: date,
        date_range_end: date,
        timeframes: list[str],
        cost_assumptions: dict[str, Any],
        notes: str = "",
        repo_dir: Path = PROJECT_ROOT,
    ) -> str:
        """Record a new experiment as 'running' and return its ID.

        Call this BEFORE running the experiment, so even a crash leaves a trace.
        """
        if date_range_start > date_range_end:
            raise RegistryError("date_range_start is after date_range_end")
        commit, dirty = git_state(repo_dir)
        experiment_id = uuid.uuid4().hex
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO experiments (
                    experiment_id, created_at, updated_at, strategy_name, strategy_version,
                    dataset_id, dataset_hash, config_hash, git_commit, git_dirty,
                    date_range_start, date_range_end, timeframes, cost_assumptions, status, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?)""",
                (
                    experiment_id, now, now, strategy_name, strategy_version,
                    dataset_id, dataset_hash, config_hash, commit,
                    None if dirty is None else int(dirty),
                    date_range_start.isoformat(), date_range_end.isoformat(),
                    json.dumps(timeframes), json.dumps(cost_assumptions, sort_keys=True), notes,
                ),
            )
        return experiment_id

    def finish_experiment(
        self,
        experiment_id: str,
        *,
        status: str,
        trade_count: Optional[int] = None,
        metrics: Optional[dict[str, Any]] = None,
        validation_status: Optional[str] = None,
        verdict: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> None:
        """Record the outcome. After this the experiment is frozen forever."""
        if status not in FINAL_STATUSES:
            raise RegistryError(f"status must be one of {FINAL_STATUSES}, got '{status}'")
        if verdict is not None and verdict not in VERDICTS:
            raise RegistryError(f"verdict must be one of {VERDICTS}, got '{verdict}'")
        current = self.get_experiment(experiment_id)  # raises if it doesn't exist
        with self._connect() as conn:
            conn.execute(
                """UPDATE experiments SET
                    status = ?, trade_count = ?, metrics = ?, validation_status = ?,
                    verdict = ?, notes = ?, updated_at = ?
                   WHERE experiment_id = ?""",
                (
                    status, trade_count,
                    None if metrics is None else json.dumps(metrics, sort_keys=True),
                    validation_status, verdict,
                    current["notes"] if notes is None else notes,
                    _now(), experiment_id,
                ),
            )

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,)).fetchone()
        if row is None:
            raise RegistryError(f"no experiment with id '{experiment_id}'")
        return self._decode(row)

    def list_experiments(self) -> list[dict[str, Any]]:
        """Every experiment ever recorded, oldest first, including failed and abandoned ones."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM experiments ORDER BY created_at, rowid").fetchall()
        return [self._decode(row) for row in rows]

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        record = dict(row)
        for key in ("timeframes", "cost_assumptions", "metrics"):
            if record[key] is not None:
                record[key] = json.loads(record[key])
        if record["git_dirty"] is not None:
            record["git_dirty"] = bool(record["git_dirty"])
        return record

    # -- acceptance-criteria changes -------------------------------------------

    def record_criteria_change(
        self,
        previous: dict[str, Any],
        new: dict[str, Any],
        reason: str,
        related_experiment_id: Optional[str] = None,
    ) -> int:
        """Permanently record a change to the acceptance criteria (CLAUDE.md Rule 10)."""
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO criteria_changes
                   (changed_at, previous_criteria, new_criteria, reason, related_experiment_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (_now(), json.dumps(previous, sort_keys=True, default=str),
                 json.dumps(new, sort_keys=True, default=str), reason, related_experiment_id),
            )
            return int(cursor.lastrowid)

    def list_criteria_changes(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM criteria_changes ORDER BY change_id").fetchall()
        result = []
        for row in rows:
            record = dict(row)
            record["previous_criteria"] = json.loads(record["previous_criteria"])
            record["new_criteria"] = json.loads(record["new_criteria"])
            result.append(record)
        return result

    # -- holdout events --------------------------------------------------------

    def record_holdout_event(self, event_type: str, holdout_start: date, holdout_end: date, reason: str) -> int:
        if event_type not in HOLDOUT_EVENT_TYPES:
            raise RegistryError(f"event_type must be one of {HOLDOUT_EVENT_TYPES}")
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO holdout_events (occurred_at, event_type, holdout_start, holdout_end, reason)
                   VALUES (?, ?, ?, ?, ?)""",
                (_now(), event_type, holdout_start.isoformat(), holdout_end.isoformat(), reason),
            )
            return int(cursor.lastrowid)

    def list_holdout_events(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM holdout_events ORDER BY event_id").fetchall()
        return [dict(row) for row in rows]

    def holdout_contaminated(self, holdout_start: date, holdout_end: date) -> bool:
        """True if this exact holdout period was ever recorded as contaminated."""
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM holdout_events
                   WHERE event_type = 'contaminated' AND holdout_start = ? AND holdout_end = ?""",
                (holdout_start.isoformat(), holdout_end.isoformat()),
            ).fetchone()
        return row is not None


    # -- experimental strategy versions ------------------------------------------

    def record_strategy_version(
        self,
        base_name: str,
        base_version: str,
        label: str,
        change_type: str,
        change: dict[str, Any],
        reason: str,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        """Permanently record a new experimental version; its number is the next free one for that strategy."""
        if change_type not in CHANGE_TYPES:
            raise RegistryError(f"change_type must be one of {CHANGE_TYPES}")
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM strategy_versions WHERE base_name = ? AND base_version = ?",
                                 (base_name, base_version)).fetchone()[0]
            version = f"{base_version}-x{int(count) + 1}"
            version_id = f"{base_name} v{version}"
            conn.execute(
                """INSERT INTO strategy_versions (version_id, created_at, base_name, base_version, version, label,
                   change_type, change, reason, evidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (version_id, _now(), base_name, base_version, version, label.strip(), change_type,
                 json.dumps(change, sort_keys=True, default=str), reason.strip(),
                 json.dumps(evidence, sort_keys=True, default=str)),
            )
        return self.get_strategy_version(version_id)

    def get_strategy_version(self, version_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM strategy_versions WHERE version_id = ?", (version_id,)).fetchone()
        if row is None:
            raise RegistryError(f"no strategy version '{version_id}'")
        return self._decode_version(row)

    def list_strategy_versions(self, base_name: Optional[str] = None) -> list[dict[str, Any]]:
        """Every experimental version, oldest first (optionally of one strategy)."""
        with self._connect() as conn:
            if base_name is None:
                rows = conn.execute("SELECT * FROM strategy_versions ORDER BY created_at, rowid").fetchall()
            else:
                rows = conn.execute("SELECT * FROM strategy_versions WHERE base_name = ? ORDER BY created_at, rowid",
                                    (base_name,)).fetchall()
        return [self._decode_version(row) for row in rows]

    @staticmethod
    def _decode_version(row: sqlite3.Row) -> dict[str, Any]:
        record = dict(row)
        record["change"] = json.loads(record["change"])
        record["evidence"] = json.loads(record["evidence"])
        return record

    def record_version_event(self, version_id: str, event: str, note: str = "",
                             experiment_id: Optional[str] = None) -> int:
        if event not in VERSION_EVENTS:
            raise RegistryError(f"event must be one of {VERSION_EVENTS}")
        self.get_strategy_version(version_id)  # refuses an unknown version with a clear message
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO strategy_version_events (version_id, occurred_at, event, note, experiment_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (version_id, _now(), event, note.strip(), experiment_id),
            )
            return int(cursor.lastrowid)

    def list_version_events(self, version_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if version_id is None:
                rows = conn.execute("SELECT * FROM strategy_version_events ORDER BY event_id").fetchall()
            else:
                rows = conn.execute("SELECT * FROM strategy_version_events WHERE version_id = ? ORDER BY event_id",
                                    (version_id,)).fetchall()
        return [dict(row) for row in rows]

    # -- improvement ideas (proposals) -------------------------------------------------

    def record_proposal_event(self, proposal_key: str, base_name: str, event: str, note: str) -> int:
        if event not in PROPOSAL_EVENTS:
            raise RegistryError(f"event must be one of {PROPOSAL_EVENTS}")
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO proposal_events (proposal_key, base_name, occurred_at, event, note)
                   VALUES (?, ?, ?, ?, ?)""",
                (proposal_key, base_name, _now(), event, note.strip()),
            )
            return int(cursor.lastrowid)

    def list_proposal_events(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM proposal_events ORDER BY event_id").fetchall()
        return [dict(row) for row in rows]
