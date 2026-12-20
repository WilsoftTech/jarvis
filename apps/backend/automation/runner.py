"""The opt-in background runner. One instance per data folder, started only by the operator.

Each tick reads the controls first: a stop request, the global pause or quiet hours mean
nothing is claimed. A due occurrence whose grant no longer matches is recorded as denied
and not run. Otherwise it is claimed, then the job, grant, pause and stop are checked again
before any work and again before the notice is shown.
"""

import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import tzinfo
from pathlib import Path
from threading import Event

from .. import emergency
from ..tools.policy import OutOfScope, Unsupported
from .actions import execute, fingerprint
from .notify import Notifier, NotifyError
from .schedule import MIN_INTERVAL, Trigger, local, next_due, quiet
from .store import AutomationUnavailable, Job, JobStore, Outcome, State

MAX_PER_TICK = 10
LATE_SECONDS = 60
COOLDOWN = MIN_INTERVAL * 60
log = logging.getLogger("jarvis")


class AlreadyRunning(Exception):
    """Another runner holds the instance lock."""


class _Halted(Exception):
    def __init__(self, outcome: Outcome) -> None:
        super().__init__(outcome.value)
        self.outcome = outcome


@contextmanager
def single_instance(path: Path) -> Iterator[None]:
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, "a+b")  # noqa: SIM115 - held for the runner's lifetime
    except OSError:
        raise AutomationUnavailable from None
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise AlreadyRunning from None
    try:
        yield
    finally:
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        handle.close()


class Runner:
    def __init__(
        self,
        store: JobStore,
        notifier: Notifier,
        *,
        clock: Callable[[], float] = time.time,
        zone: tzinfo | None = None,
        stop: Event | None = None,
        budget: int = MAX_PER_TICK,
        flag: Path | None = None,
    ) -> None:
        self.store = store
        self.notifier = notifier
        self.clock = clock
        self.zone = zone
        self.stop = stop if stop is not None else Event()
        self.budget = budget
        self.flag = flag

    # One pass ----------------------------------------------------------------------

    def tick(self) -> list[tuple[int, Outcome]]:
        now = self.clock()
        if emergency.active(self.flag):
            self.stop.set()
            return []
        controls = self.store.controls()
        if self.stop.is_set() or controls.stop_requested or controls.paused:
            return []
        if quiet(now, controls.quiet, self.zone):
            return []
        results = []
        for job in self.store.active(due_by=now):
            if len(results) >= self.budget or self.stop.is_set():
                break
            result = self._consider(job, now)
            if result is not None:
                results.append((job.id, result))
        return results

    def _consider(self, job: Job, now: float) -> Outcome | None:
        current = int(now)
        observed = None
        note = ""
        if job.trigger is Trigger.FILE:
            if not job.permitted or (job.next_due is not None and now < job.next_due):
                return None
            due, following, finished = current, current + COOLDOWN, False
            try:
                observed = fingerprint(job.trigger_arguments)
            except (OutOfScope, Unsupported, OSError):
                return self._record(job, due, Outcome.DENIED, following, finished)
            if observed == job.fingerprint:
                return None
        else:
            if job.next_due is None or now < job.next_due:
                return None
            due = job.next_due
            following = next_due(job.trigger, job.trigger_arguments, due, now, self.zone)
            finished = job.trigger is Trigger.ONCE
            if not job.permitted:
                return self._record(job, due, Outcome.DENIED, following, finished)
            if now - due > LATE_SECONDS:
                note = "due " + local(due, self.zone).strftime("%Y-%m-%d %H:%M")
        run = self.store.claim(job, due, following, finished, observed)
        if run is None:
            return None
        outcome = self._dispatch(job, note)
        self.store.finish(run, outcome)
        log.info(f"automation_run_{outcome.value}")
        return outcome

    def _record(
        self, job: Job, due: int, outcome: Outcome, following: int | None, finished: bool
    ) -> Outcome | None:
        if not self.store.record(job, due, outcome, following, finished):
            return None
        log.info(f"automation_run_{outcome.value}")
        return outcome

    def _check(self, job: Job) -> None:
        if self.stop.is_set() or emergency.active(self.flag):
            self.stop.set()
            raise _Halted(Outcome.CANCELLED)
        current, controls = self.store.snapshot(job.id)
        if (
            current is None
            or current.state not in (State.ACTIVE, State.FINISHED)
            or controls.paused
            or controls.stop_requested
        ):
            raise _Halted(Outcome.CANCELLED)
        if not current.permitted:
            raise _Halted(Outcome.DENIED)

    def _dispatch(self, job: Job, note: str) -> Outcome:
        try:
            self._check(job)
            notice = execute(job.name, job.action, job.arguments, lambda: self._check(job), note)
            self._check(job)
            self.notifier.show(notice)
        except _Halted as halted:
            return halted.outcome
        except OutOfScope:
            return Outcome.DENIED
        except (Unsupported, NotifyError, OSError, AutomationUnavailable):
            return Outcome.FAILED
        return Outcome.DONE

    # Loop --------------------------------------------------------------------------

    def serve(self, tick_seconds: float, lock: Path, *, once: bool = False) -> None:
        """Hold the instance lock and run until stopped. Stale claims are never repeated."""
        with single_instance(lock), emergency.SharedStop(self.stop, self.flag):
            self.store.request_stop(False)
            self.store.interrupt_stale()
            log.info("automation_started")
            try:
                while not self.stop.is_set():
                    self.tick()
                    if once:
                        break
                    self._wait(tick_seconds)
            finally:
                log.info("automation_stopped")

    def _wait(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while not self.stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if self.store.controls().stop_requested:
                self.stop.set()
                return
            self.stop.wait(min(1.0, remaining))
