"""Bounded task planning and execution. No desktop imports or model inputs."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event, Lock
from time import monotonic

from ..control.gate import Action, Denied, Driver, Gate, Review

MAX_STEPS = 5
TASK_SECONDS = 90
log = logging.getLogger("jarvis")


@dataclass(frozen=True)
class Goal:
    note: str = field(repr=False)
    toggle: bool = True
    inspect_scroll: bool = False


def plan(goal: Goal) -> tuple[Action, ...]:
    """Dry run and live execution share the same deterministic decomposition."""
    if (
        type(goal) is not Goal
        or type(goal.toggle) is not bool
        or type(goal.inspect_scroll) is not bool
    ):
        raise ValueError("Unsupported task")
    if type(goal.note) is not str or not (
        1 <= len(goal.note) <= 64 and goal.note.isascii() and goal.note.isprintable()
    ):
        raise ValueError("Enter 1–64 printable ASCII characters")
    steps = [Action.LAUNCH, Action.TYPE]
    if goal.toggle:
        steps.append(Action.CLICK)
    if goal.inspect_scroll:
        steps.extend((Action.DOWN, Action.UP))
    return tuple(steps)


class Outcome(StrEnum):
    COMPLETED = "task_completed"
    CANCELLED = "task_cancelled"
    EXPIRED = "task_expired"
    FAILED = "task_failed"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    verified: int


class Task:
    """One task per instance. The operator and hotkey share a stop latch."""

    def __init__(
        self,
        driver: Driver,
        stopped: Event,
        *,
        limit: int = MAX_STEPS,
        clock: Callable[[], float] = monotonic,
    ):
        if type(limit) is not int or not 1 <= limit <= MAX_STEPS:
            raise ValueError("Invalid step limit")
        self._gate = Gate(driver, stopped, clock)
        self._clock = clock
        self._stop = stopped
        self._limit = limit
        self._started = Lock()

    def run(self, goal: Goal, confirm: Callable[[Review, int, float], bool]) -> Result:
        steps = plan(goal)
        if not self._started.acquire(blocking=False):
            raise Denied
        deadline = self._clock() + TASK_SECONDS
        verified = 0
        log.info("task_started")
        try:
            if len(steps) > self._limit:
                raise Denied
            for index, action in enumerate(steps, 1):
                if index > self._limit or self._stop.is_set() or self._clock() >= deadline:
                    raise Denied
                review = self._gate.review(action, goal.note if action is Action.TYPE else "")
                expires = min(deadline, review.expires)
                if self._stop.is_set() or self._clock() >= expires:
                    raise Denied
                log.info("step_proposed")
                approved = confirm(review, index, expires)
                if self._clock() >= expires:
                    raise TimeoutError
                if approved is not True or self._stop.is_set():
                    self._stop.set()
                    raise Denied
                log.info("step_approved")
                self._gate.approve_once(review, task_deadline=deadline)
                verified += 1
                log.info("step_verified")
            outcome = Outcome.COMPLETED
        except TimeoutError:
            outcome = Outcome.EXPIRED
        except (Denied, OSError):
            if self._stop.is_set():
                outcome = Outcome.CANCELLED
            elif self._clock() >= deadline:
                outcome = Outcome.EXPIRED
            else:
                outcome = Outcome.FAILED
        finally:
            self._gate.cancel()
        log.info(outcome.value)
        return Result(outcome, verified)
