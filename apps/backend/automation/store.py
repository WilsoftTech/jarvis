"""SQLite job store. Standard library only.

A run is claimed by inserting a row keyed by job and due time in the same transaction that
advances the job's schedule. The key is unique, so an occurrence can be claimed once even
across restarts. Claims are made before dispatch: a run cut short by a crash is marked
interrupted on the next start and never repeated. Runs store outcome codes, never content.
"""

import json
import logging
import sqlite3
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Self

from ..tools.policy import Unsupported
from ..version import VERSION
from .actions import Action, grant_digest
from .schedule import Trigger, first_due, parse_clock

SCHEMA_VERSION = 1
MAX_JOBS = 100
MAX_RUNS = 1000
MAX_LIST = 200
log = logging.getLogger("jarvis")


class State(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    FINISHED = "finished"


class Outcome(StrEnum):
    CLAIMED = "claimed"
    DONE = "done"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class AutomationUnavailable(Exception):
    """The local job store could not be opened, read or written."""


@dataclass(frozen=True)
class Job:
    id: int
    name: str
    action: Action
    arguments: dict
    trigger: Trigger
    trigger_arguments: dict
    state: State
    granted: str | None
    next_due: int | None
    fingerprint: str | None
    created: int

    @property
    def permitted(self) -> bool:
        expected = grant_digest(
            self.name, self.action, self.arguments, self.trigger, self.trigger_arguments
        )
        return self.granted == expected


@dataclass(frozen=True)
class Run:
    id: int
    job_id: int
    due: int
    claimed: int
    finished: int | None
    outcome: Outcome


@dataclass(frozen=True)
class Controls:
    paused: bool
    quiet: tuple[str, str] | None
    stop_requested: bool


_SCHEMA = """
CREATE TABLE IF NOT EXISTS automation_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    quiet_start TEXT,
    quiet_end TEXT,
    stop_requested INTEGER NOT NULL DEFAULT 0 CHECK (stop_requested IN (0, 1)),
    CHECK ((quiet_start IS NULL) = (quiet_end IS NULL))
);
CREATE TABLE IF NOT EXISTS automation_job (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
    action TEXT NOT NULL CHECK (action IN ('notify', 'search_count')),
    arguments TEXT NOT NULL,
    trigger TEXT NOT NULL CHECK (trigger IN ('once', 'interval', 'daily', 'file_changed')),
    trigger_arguments TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('active', 'paused', 'cancelled', 'finished')),
    granted TEXT,
    next_due INTEGER,
    fingerprint TEXT,
    created INTEGER NOT NULL,
    app_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS automation_job_due ON automation_job (state, next_due);
CREATE TABLE IF NOT EXISTS automation_run (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES automation_job (id) ON DELETE CASCADE,
    due INTEGER NOT NULL,
    claimed INTEGER NOT NULL,
    finished INTEGER,
    outcome TEXT NOT NULL CHECK (
        outcome IN ('claimed', 'done', 'failed', 'denied', 'cancelled', 'interrupted')
    ),
    UNIQUE (job_id, due)
);
"""

_JOB = (
    "SELECT id, name, action, arguments, trigger, trigger_arguments, state, granted, "
    "next_due, fingerprint, created FROM automation_job"
)


def _job(row: tuple) -> Job:
    return Job(
        row[0],
        row[1],
        Action(row[2]),
        json.loads(row[3]),
        Trigger(row[4]),
        json.loads(row[5]),
        State(row[6]),
        row[7],
        row[8],
        row[9],
        row[10],
    )


def _json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class JobStore:
    def __init__(
        self, path: Path, *, app_version: str = VERSION, clock: Callable[[], float] = time.time
    ) -> None:
        self.path = Path(path)
        self.app_version = app_version
        self.clock = clock
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # executescript commits on its own, so the schema is created outside _session.
            with closing(sqlite3.connect(self.path, timeout=3, isolation_level=None)) as setup:
                # Rollback journaling with full sync keeps each claim durable before dispatch.
                setup.execute("PRAGMA journal_mode = DELETE")
                setup.executescript(_SCHEMA)
            with self._session(immediate=True) as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO automation_meta (id, schema_version) VALUES (1, ?)",
                    (SCHEMA_VERSION,),
                )
                (version,) = connection.execute(
                    "SELECT schema_version FROM automation_meta WHERE id = 1"
                ).fetchone()
            if version != SCHEMA_VERSION:
                raise AutomationUnavailable
        except (OSError, sqlite3.Error):
            raise AutomationUnavailable from None

    def _connection(self) -> sqlite3.Connection:
        # Caller holds the store lock. One connection per store avoids reopening the file.
        if self._db is None:
            db = sqlite3.connect(
                self.path, timeout=3, isolation_level=None, check_same_thread=False
            )
            db.execute("PRAGMA foreign_keys = ON")
            self._db = db
            self._finalizer = weakref.finalize(self, db.close)
        return self._db

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._finalizer()
                self._db = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @contextmanager
    def _session(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                db = self._connection()
                db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
                try:
                    yield db
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
            except sqlite3.Error:
                # A connection in an unknown state is discarded rather than reused.
                if self._db is not None:
                    self._finalizer()
                    self._db = None
                raise AutomationUnavailable from None

    def _now(self) -> int:
        return int(self.clock())

    # Jobs --------------------------------------------------------------------------

    def add(
        self,
        name: str,
        action: Action,
        arguments: dict,
        trigger: Trigger,
        trigger_arguments: dict,
        *,
        fingerprint: str | None = None,
    ) -> Job:
        """Store an approved job. Callers validate and obtain approval first."""
        now = self._now()
        granted = grant_digest(name, action, arguments, trigger, trigger_arguments)
        with self._session(immediate=True) as db:
            (count,) = db.execute(
                "SELECT count(*) FROM automation_job WHERE state IN ('active', 'paused')"
            ).fetchone()
            if count >= MAX_JOBS:
                raise Unsupported(f"At most {MAX_JOBS} jobs can be scheduled")
            cursor = db.execute(
                "INSERT INTO automation_job (name, action, arguments, trigger, "
                "trigger_arguments, state, granted, next_due, fingerprint, created, app_version) "
                "VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)",
                (
                    name,
                    action.value,
                    _json(arguments),
                    trigger.value,
                    _json(trigger_arguments),
                    granted,
                    first_due(trigger, trigger_arguments, now),
                    fingerprint,
                    now,
                    self.app_version,
                ),
            )
            job = _job(db.execute(f"{_JOB} WHERE id = ?", (cursor.lastrowid,)).fetchone())
        log.info("automation_job_added")
        return job

    def get(self, job_id: int) -> Job | None:
        with self._session() as db:
            row = db.execute(f"{_JOB} WHERE id = ?", (job_id,)).fetchone()
        return _job(row) if row else None

    def jobs(self, *, include_closed: bool = False) -> list[Job]:
        where = "" if include_closed else " WHERE state IN ('active', 'paused')"
        with self._session() as db:
            rows = db.execute(f"{_JOB}{where} ORDER BY id LIMIT ?", (MAX_LIST,)).fetchall()
        return [_job(row) for row in rows]

    def active(self, *, due_by: float | None = None) -> list[Job]:
        # File triggers can be armed with no timestamp. Keep them eligible.
        query = f"{_JOB} WHERE state = 'active'"
        if due_by is not None:
            query += " AND (next_due IS NULL OR next_due <= ?)"
        with self._session() as db:
            rows = db.execute(
                query + " ORDER BY id", () if due_by is None else (due_by,)
            ).fetchall()
        return [_job(row) for row in rows]

    def _transition(self, job_id: int, allowed: tuple[State, ...], new: State) -> bool:
        marks = ", ".join("?" for _ in allowed)
        with self._session(immediate=True) as db:
            cursor = db.execute(
                f"UPDATE automation_job SET state = ? WHERE id = ? AND state IN ({marks})",
                (new.value, job_id, *(state.value for state in allowed)),
            )
        return cursor.rowcount == 1

    def pause(self, job_id: int) -> bool:
        return self._transition(job_id, (State.ACTIVE,), State.PAUSED)

    def resume(self, job_id: int) -> bool:
        return self._transition(job_id, (State.PAUSED,), State.ACTIVE)

    def cancel(self, job_id: int) -> bool:
        changed = self._transition(job_id, (State.ACTIVE, State.PAUSED), State.CANCELLED)
        if changed:
            with self._session(immediate=True) as db:
                db.execute(
                    "UPDATE automation_job SET granted = NULL, next_due = NULL WHERE id = ?",
                    (job_id,),
                )
            log.info("automation_job_cancelled")
        return changed

    def revoke(self, job_id: int) -> bool:
        with self._session(immediate=True) as db:
            cursor = db.execute(
                "UPDATE automation_job SET granted = NULL WHERE id = ? AND granted IS NOT NULL "
                "AND state IN ('active', 'paused')",
                (job_id,),
            )
        if cursor.rowcount:
            log.info("automation_grant_revoked")
        return cursor.rowcount == 1

    def regrant(self, job: Job) -> bool:
        """Restore approval for a job exactly as the operator reviewed it."""
        digest = grant_digest(
            job.name, job.action, job.arguments, job.trigger, job.trigger_arguments
        )
        with self._session(immediate=True) as db:
            cursor = db.execute(
                "UPDATE automation_job SET granted = ? WHERE id = ? AND name = ? AND action = ? "
                "AND arguments = ? AND trigger = ? AND trigger_arguments = ? "
                "AND state IN ('active', 'paused')",
                (
                    digest,
                    job.id,
                    job.name,
                    job.action.value,
                    _json(job.arguments),
                    job.trigger.value,
                    _json(job.trigger_arguments),
                ),
            )
        if cursor.rowcount:
            log.info("automation_grant_restored")
        return cursor.rowcount == 1

    # Controls ----------------------------------------------------------------------

    def controls(self) -> Controls:
        with self._session() as db:
            paused, start, end, stop = db.execute(
                "SELECT paused, quiet_start, quiet_end, stop_requested FROM automation_meta"
            ).fetchone()
        return Controls(bool(paused), (start, end) if start else None, bool(stop))

    def snapshot(self, job_id: int) -> tuple[Job | None, Controls]:
        """A job and the controls read together, for the checks around each dispatch."""
        with self._session() as db:
            row = db.execute(f"{_JOB} WHERE id = ?", (job_id,)).fetchone()
            paused, start, end, stop = db.execute(
                "SELECT paused, quiet_start, quiet_end, stop_requested FROM automation_meta"
            ).fetchone()
        controls = Controls(bool(paused), (start, end) if start else None, bool(stop))
        return (_job(row) if row else None), controls

    def set_paused(self, paused: bool) -> None:
        with self._session(immediate=True) as db:
            db.execute("UPDATE automation_meta SET paused = ?", (int(paused),))
        if paused:
            log.info("automation_paused")
        else:
            log.info("automation_resumed")

    def set_quiet(self, window: tuple[str, str] | None) -> None:
        if window is not None:
            start, end = (parse_clock(value).strftime("%H:%M") for value in window)
            if start == end:
                raise Unsupported("Quiet hours need different start and end times")
            window = (start, end)
        with self._session(immediate=True) as db:
            db.execute(
                "UPDATE automation_meta SET quiet_start = ?, quiet_end = ?",
                window if window else (None, None),
            )

    def request_stop(self, requested: bool = True) -> None:
        with self._session(immediate=True) as db:
            db.execute("UPDATE automation_meta SET stop_requested = ?", (int(requested),))

    # Runs --------------------------------------------------------------------------

    def claim(
        self,
        job: Job,
        due: int,
        next_due: int | None,
        finished: bool,
        fingerprint: str | None = None,
    ) -> int | None:
        """Claim one occurrence if the job is still exactly as read. None if not claimable."""
        now = self._now()
        with self._session(immediate=True) as db:
            current = db.execute(f"{_JOB} WHERE id = ?", (job.id,)).fetchone()
            (paused,) = db.execute("SELECT paused FROM automation_meta").fetchone()
            if paused or current is None or _job(current) != job or job.state is not State.ACTIVE:
                return None
            try:
                cursor = db.execute(
                    "INSERT INTO automation_run (job_id, due, claimed, outcome) "
                    "VALUES (?, ?, ?, 'claimed')",
                    (job.id, due, now),
                )
            except sqlite3.IntegrityError:
                return None
            db.execute(
                "UPDATE automation_job SET next_due = ?, state = ?, fingerprint = ? WHERE id = ?",
                (
                    next_due,
                    State.FINISHED.value if finished else job.state.value,
                    job.fingerprint if fingerprint is None else fingerprint,
                    job.id,
                ),
            )
            return cursor.lastrowid

    def record(
        self,
        job: Job,
        due: int,
        outcome: Outcome,
        next_due: int | None,
        finished: bool,
        fingerprint: str | None = None,
    ) -> bool:
        """Record an occurrence that is not dispatched, such as a denied run."""
        run = self.claim(job, due, next_due, finished, fingerprint)
        if run is not None:
            self.finish(run, outcome)
        return run is not None

    def finish(self, run_id: int, outcome: Outcome) -> None:
        with self._session(immediate=True) as db:
            db.execute(
                "UPDATE automation_run SET outcome = ?, finished = ? WHERE id = ? "
                "AND outcome = 'claimed'",
                (outcome.value, self._now(), run_id),
            )
            db.execute(
                "DELETE FROM automation_run WHERE id <= "
                "(SELECT id FROM automation_run ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (MAX_RUNS,),
            )

    def interrupt_stale(self) -> int:
        """Mark claims left by an earlier process. They are never dispatched again."""
        with self._session(immediate=True) as db:
            cursor = db.execute(
                "UPDATE automation_run SET outcome = 'interrupted', finished = ? "
                "WHERE outcome = 'claimed'",
                (self._now(),),
            )
        if cursor.rowcount:
            log.info("automation_runs_interrupted")
        return cursor.rowcount

    def runs(self, job_id: int | None = None, limit: int = 50) -> list[Run]:
        limit = max(1, min(limit, MAX_LIST))
        query = "SELECT id, job_id, due, claimed, finished, outcome FROM automation_run"
        values: tuple = ()
        if job_id is not None:
            query += " WHERE job_id = ?"
            values = (job_id,)
        with self._session() as db:
            rows = db.execute(f"{query} ORDER BY id DESC LIMIT ?", (*values, limit)).fetchall()
        return [Run(*row[:5], Outcome(row[5])) for row in rows]
