"""Single-use review and dispatch for one interactive operator."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event, Lock
from time import monotonic
from typing import Protocol


class Denied(Exception):
    """No further steps permitted. Already delivered effects may remain."""


class Action(StrEnum):
    LAUNCH = "Launch practice pad"
    MOVE = "Move pointer to checkbox"
    CLICK = "Click checkbox"
    TYPE = "Type into practice editor"
    DOWN = "Scroll down three lines"
    UP = "Scroll up three lines"
    MAXIMIZE = "Maximize pad"
    RESTORE = "Restore pad"


@dataclass(frozen=True)
class Target:
    pid: int
    window: int
    control: int
    bounds: tuple[int, int, int, int]
    maximized: bool


@dataclass(frozen=True)
class Review:
    action: Action
    target: Target | None
    expires: float
    text: str = field(repr=False)


class Driver(Protocol):
    def resolve(self, action: Action) -> Target | None: ...
    def perform(
        self, action: Action, target: Target | None, char: str, check: Callable[[], None]
    ) -> None: ...


class ApprovalGate:
    """Shared one-shot authorization for desktop and browser adapters."""

    def __init__(self, stopped: Event, clock: Callable[[], float] = monotonic):
        self._stop = stopped
        self._clock = clock
        self._lock = Lock()
        self._pending: object | None = None

    def cancel(self) -> None:
        with self._lock:
            self._pending = None

    def _consume(self, review: object, expires: float) -> None:
        # Caller holds the gate lock through consumption.
        if self._pending is None or self._pending is not review:
            raise Denied
        self._pending = None
        if self._stop.is_set() or self._clock() >= expires:
            raise Denied


class Gate(ApprovalGate):
    def __init__(self, driver: Driver, stopped: Event, clock: Callable[[], float] = monotonic):
        super().__init__(stopped, clock)
        self._driver = driver

    def review(self, action: Action, text: str = "") -> Review:
        with self._lock:
            self._pending = None
            if self._stop.is_set() or type(action) is not Action or type(text) is not str:
                raise Denied
            if action is Action.TYPE:
                if not (1 <= len(text) <= 64 and text.isascii() and text.isprintable()):
                    raise Denied
            elif text:
                raise Denied
            target = self._driver.resolve(action)
            if (target is None) != (action is Action.LAUNCH):
                raise Denied
            self._pending = Review(action, target, self._clock() + 30, text)
            return self._pending

    def approve_once(
        self,
        review: Review,
        *,
        task_deadline: float | None = None,
        abort: Event | None = None,
    ) -> None:
        """Dispatch once. abort ends this dispatch only. The stop latch ends all work."""
        with self._lock:
            if type(review) is not Review:
                raise Denied
            self._consume(review, review.expires)
            deadline = self._clock() + 6
            if task_deadline is not None:
                deadline = min(deadline, task_deadline)

            def check() -> None:
                if (
                    self._stop.is_set()
                    or (abort is not None and abort.is_set())
                    or self._clock() >= deadline
                ):
                    raise Denied

            check()
            for index, char in enumerate(review.text or ("",)):
                if index and self._stop.wait(0.05):
                    raise Denied
                check()
                if self._driver.resolve(review.action) != review.target:
                    raise Denied
                check()
                self._driver.perform(review.action, review.target, char, check)
                check()
