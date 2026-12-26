"""The research job queue: what the continuous research engine plans, runs, finishes, fails and retries.

What this file does
-------------------
It adds four tables to the experiment database (db/marketlab.sqlite), next to the experiments they produce:

- research_candidates   every research hypothesis ever created: its exact rules (spec), a fingerprint of them
                        (spec_hash, UNIQUE: the same rules are never created twice), where it came from and the
                        research question it answers
- research_jobs         every job ever queued: screen or validate one candidate (UNIQUE per kind and candidate, so
                        a test is never queued twice)
- research_job_events   what happened to each job: started, finished, failed, abandoned (with the result)
- research_activity     a plain-language history of what the engine did (cycles, decisions, budget notes)

Like the rest of the database, these tables are append-only, enforced by triggers: nothing is ever edited or
deleted. A job's state is therefore derived from its events, never stored as a label:
    queued    no event yet, or the last attempt failed/was abandoned with attempts left
    running   the last event is 'started'
    done      a 'finished' event exists
    gave up   failed or abandoned `max_attempts` times
A job "running" for longer than the stale limit (the worker died) gets an 'abandoned' event and is retried.

Claiming a job happens inside one write transaction (BEGIN IMMEDIATE), so two workers can't take the same job.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

JOB_KINDS = ("screen", "validate")
JOB_EVENTS = ("started", "finished", "failed", "abandoned")
ORIGINS = ("coverage", "refinement")

_TABLES = ("research_candidates", "research_jobs", "research_job_events", "research_activity")

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS research_candidates (
    candidate_id  TEXT PRIMARY KEY,
    created_at    TEXT NOT NULL,
    family        TEXT NOT NULL,
    spec          TEXT NOT NULL,
    spec_hash     TEXT NOT NULL UNIQUE,
    origin        TEXT NOT NULL CHECK (origin IN {ORIGINS}),
    parent_id     TEXT REFERENCES research_candidates(candidate_id),
    depth         INTEGER NOT NULL CHECK (depth >= 0),
    question      TEXT NOT NULL CHECK (length(trim(question)) > 0),
    difference    TEXT NOT NULL CHECK (length(trim(difference)) > 0)
);

CREATE TABLE IF NOT EXISTS research_jobs (
    job_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN {JOB_KINDS}),
    candidate_id  TEXT NOT NULL REFERENCES research_candidates(candidate_id),
    priority      INTEGER NOT NULL,
    reason        TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    UNIQUE (kind, candidate_id)
);

CREATE TABLE IF NOT EXISTS research_job_events (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL REFERENCES research_jobs(job_id),
    occurred_at   TEXT NOT NULL,
    event         TEXT NOT NULL CHECK (event IN {JOB_EVENTS}),
    worker        TEXT NOT NULL DEFAULT '',
    message       TEXT NOT NULL DEFAULT '',
    result        TEXT,
    experiment_id TEXT
);

CREATE TABLE IF NOT EXISTS research_activity (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at   TEXT NOT NULL,
    kind          TEXT NOT NULL,
    message       TEXT NOT NULL CHECK (length(trim(message)) > 0),
    details       TEXT
);
""" + "".join(f"""
CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, 'research history is permanent: rows are never deleted'); END;
CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, 'research history is permanent: rows are never changed; add a new event instead'); END;
""" for t in _TABLES)


class QueueError(Exception):
    """A research-queue operation was refused or failed."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Job:
    job_id: int
    kind: str
    candidate_id: str
    priority: int
    reason: str
    created_at: str
    state: str                 # queued | running | done | gave up
    attempts: int
    last_event: Optional[dict[str, Any]]


class ResearchQueue:
    """Read and write the research tables. Creating it creates them (in the experiment database)."""

    def __init__(self, db_path: Path, clock=_now) -> None:
        self.db_path = Path(db_path)
        self.clock = clock
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            conn.executescript(_SCHEMA)        # runs (and commits) on its own, outside the transaction helper
        finally:
            conn.close()

    @contextmanager
    def _connect(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.execute("COMMIT")
        except sqlite3.DatabaseError as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise QueueError(str(exc)) from exc
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # -- candidates ----------------------------------------------------------------------------------------------

    def add_candidate(self, *, family: str, spec: dict[str, Any], spec_hash: str, origin: str, question: str,
                      difference: str, parent_id: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Record a new hypothesis. Returns None (and records nothing) if the same rules already exist."""
        with self._connect(immediate=True) as conn:
            if conn.execute("SELECT 1 FROM research_candidates WHERE spec_hash = ?", (spec_hash,)).fetchone():
                return None
            depth = 0
            if parent_id is not None:
                parent = conn.execute("SELECT depth FROM research_candidates WHERE candidate_id = ?",
                                      (parent_id,)).fetchone()
                if parent is None:
                    raise QueueError(f"no candidate '{parent_id}'")
                depth = int(parent["depth"]) + 1
            count = conn.execute("SELECT COUNT(*) FROM research_candidates").fetchone()[0]
            candidate_id = f"C{int(count) + 1:04d}"
            conn.execute(
                """INSERT INTO research_candidates (candidate_id, created_at, family, spec, spec_hash, origin,
                   parent_id, depth, question, difference) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (candidate_id, _iso(self.clock()), family, json.dumps(spec, sort_keys=True), spec_hash, origin,
                 parent_id, depth, question.strip(), difference.strip()))
        return self.get_candidate(candidate_id)

    def get_candidate(self, candidate_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM research_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if row is None:
            raise QueueError(f"no candidate '{candidate_id}'")
        return {**dict(row), "spec": json.loads(row["spec"])}

    def list_candidates(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM research_candidates ORDER BY candidate_id").fetchall()
        return [{**dict(r), "spec": json.loads(r["spec"])} for r in rows]

    def known_hashes(self) -> set[str]:
        with self._connect() as conn:
            return {r[0] for r in conn.execute("SELECT spec_hash FROM research_candidates")}

    # -- jobs ------------------------------------------------------------------------------------------------------

    def enqueue(self, kind: str, candidate_id: str, priority: int, reason: str) -> Optional[int]:
        """Queue a job. Returns None if that exact job (kind + candidate) was ever queued before."""
        if kind not in JOB_KINDS:
            raise QueueError(f"kind must be one of {JOB_KINDS}")
        with self._connect(immediate=True) as conn:
            if conn.execute("SELECT 1 FROM research_jobs WHERE kind = ? AND candidate_id = ?",
                            (kind, candidate_id)).fetchone():
                return None
            cur = conn.execute(
                "INSERT INTO research_jobs (created_at, kind, candidate_id, priority, reason) VALUES (?, ?, ?, ?, ?)",
                (_iso(self.clock()), kind, candidate_id, int(priority), reason.strip()))
            return int(cur.lastrowid)

    def _events(self, conn: sqlite3.Connection) -> dict[int, list[dict[str, Any]]]:
        out: dict[int, list[dict[str, Any]]] = {}
        for row in conn.execute("SELECT * FROM research_job_events ORDER BY event_id"):
            event = dict(row)
            event["result"] = json.loads(event["result"]) if event["result"] else None
            out.setdefault(int(row["job_id"]), []).append(event)
        return out

    @staticmethod
    def _state(events: list[dict[str, Any]], max_attempts: int) -> tuple[str, int]:
        attempts = sum(1 for e in events if e["event"] == "started")
        if any(e["event"] == "finished" for e in events):
            return "done", attempts
        if events and events[-1]["event"] == "started":
            return "running", attempts
        if attempts >= max_attempts:
            return "gave up", attempts
        return "queued", attempts

    def jobs(self, max_attempts: int = 3) -> list[Job]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM research_jobs ORDER BY job_id").fetchall()
            events = self._events(conn)
        out = []
        for r in rows:
            ev = events.get(int(r["job_id"]), [])
            state, attempts = self._state(ev, max_attempts)
            out.append(Job(int(r["job_id"]), r["kind"], r["candidate_id"], int(r["priority"]), r["reason"],
                           r["created_at"], state, attempts, ev[-1] if ev else None))
        return out

    def events(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [e for evs in self._events(conn).values() for e in evs]

    def claim(self, worker: str, max_attempts: int = 3, kinds: tuple[str, ...] = JOB_KINDS,
              exclude: frozenset[int] = frozenset()) -> Optional[Job]:
        """Take the next queued job (highest priority, then oldest) and record 'started'. None if nothing is queued.

        `exclude`: job ids not to take now (a cycle never retries a job it already tried; the next cycle does).
        """
        with self._connect(immediate=True) as conn:
            events = self._events(conn)
            rows = conn.execute("SELECT * FROM research_jobs ORDER BY priority DESC, job_id").fetchall()
            for r in rows:
                if r["kind"] not in kinds or int(r["job_id"]) in exclude:
                    continue
                state, attempts = self._state(events.get(int(r["job_id"]), []), max_attempts)
                if state != "queued":
                    continue
                conn.execute("INSERT INTO research_job_events (job_id, occurred_at, event, worker) VALUES (?, ?, 'started', ?)",
                             (int(r["job_id"]), _iso(self.clock()), worker))
                return Job(int(r["job_id"]), r["kind"], r["candidate_id"], int(r["priority"]), r["reason"],
                           r["created_at"], "running", attempts + 1, None)
        return None

    def _record(self, job_id: int, event: str, worker: str, message: str = "", result: Optional[dict] = None,
                experiment_id: Optional[str] = None) -> None:
        with self._connect(immediate=True) as conn:
            evs = self._events(conn).get(int(job_id), [])
            if not evs or evs[-1]["event"] != "started":
                raise QueueError(f"job {job_id} is not running, so it can't be marked {event}")
            conn.execute(
                """INSERT INTO research_job_events (job_id, occurred_at, event, worker, message, result, experiment_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (int(job_id), _iso(self.clock()), event, worker, message,
                 None if result is None else json.dumps(result, sort_keys=True, default=str), experiment_id))

    def finish(self, job_id: int, worker: str, result: dict[str, Any], experiment_id: Optional[str], message: str = "") -> None:
        self._record(job_id, "finished", worker, message, result, experiment_id)

    def fail(self, job_id: int, worker: str, message: str) -> None:
        self._record(job_id, "failed", worker, message)

    def recover_stale(self, stale_minutes: float, worker: str) -> list[int]:
        """Record 'abandoned' for every job that has been 'running' longer than the limit (its worker died)."""
        limit = self.clock() - timedelta(minutes=stale_minutes)
        abandoned = []
        with self._connect(immediate=True) as conn:
            for job_id, evs in self._events(conn).items():
                last = evs[-1]
                if last["event"] == "started" and datetime.fromisoformat(last["occurred_at"]) < limit:
                    conn.execute(
                        """INSERT INTO research_job_events (job_id, occurred_at, event, worker, message)
                           VALUES (?, ?, 'abandoned', ?, ?)""",
                        (job_id, _iso(self.clock()), worker,
                         f"still running after {stale_minutes:g} minutes: its worker stopped; it will be retried"))
                    abandoned.append(job_id)
        return abandoned

    def job_results(self) -> dict[int, dict[str, Any]]:
        """The 'finished' event of every done job, by job id."""
        return {e["job_id"]: e for e in self.events() if e["event"] == "finished"}

    # -- activity history ------------------------------------------------------------------------------------------

    def log(self, kind: str, message: str, details: Optional[dict[str, Any]] = None) -> None:
        with self._connect(immediate=True) as conn:
            conn.execute("INSERT INTO research_activity (occurred_at, kind, message, details) VALUES (?, ?, ?, ?)",
                         (_iso(self.clock()), kind, message.strip(),
                          None if details is None else json.dumps(details, sort_keys=True, default=str)))

    def activity(self, limit: Optional[int] = None) -> list[dict[str, Any]]:
        """Newest first."""
        with self._connect() as conn:
            sql = "SELECT * FROM research_activity ORDER BY event_id DESC" + (" LIMIT ?" if limit else "")
            rows = conn.execute(sql, (limit,) if limit else ()).fetchall()
        return [{**dict(r), "details": json.loads(r["details"]) if r["details"] else None} for r in rows]
