"""One review per step, single use, 30-second expiry, rechecked against a fresh target."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from time import monotonic

from ..control.gate import ApprovalGate, Denied
from .driver import Driver, Refused, Target
from .steps import Kind, Step

REVIEW_SECONDS = 30
DISPATCH_SECONDS = 6
PER_CHARACTER = 0.05


@dataclass(frozen=True)
class Review:
    index: int
    step: Step
    target: Target | None
    expires: float


class StepGate(ApprovalGate):
    def __init__(self, driver: Driver, stopped: Event, clock: Callable[[], float] = monotonic):
        super().__init__(stopped, clock)
        self._driver = driver

    def review(self, index: int, step: Step) -> Review:
        with self._lock:
            self._pending = None
            if self._stop.is_set() or type(step) is not Step:
                raise Denied
            target = self._driver.resolve(step)
            self._pending = Review(index, step, target, self._clock() + REVIEW_SECONDS)
            return self._pending

    def approve_once(
        self, review: Review, *, abort: Event | None = None, task_deadline: float | None = None
    ) -> str:
        """Dispatch the reviewed step once, if its target has not changed since review."""
        with self._lock:
            if type(review) is not Review:
                raise Denied
            self._consume(review, review.expires)
            allowance = DISPATCH_SECONDS
            if review.step.kind is Kind.TYPE:
                allowance += PER_CHARACTER * len(review.step.text)
            if review.step.kind is Kind.LAUNCH:
                allowance += 10
            deadline = self._clock() + allowance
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
            if self._driver.resolve(review.step) != review.target:
                raise Refused("The target changed after review, so the step did not run.")
            check()
            return self._driver.perform(review.step, review.target, check)
