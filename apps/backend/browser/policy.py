"""The browser may consume one exact navigation per approved request."""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event
from time import monotonic
from urllib.parse import urlencode

from ..control.gate import ApprovalGate, Denied

FORM = "https://practice.invalid/form"
RECEIPT = "https://receipt.invalid/submit"
log = logging.getLogger("jarvis")


class Step(StrEnum):
    OPEN = "Start isolated Edge and open the practice form"
    FILL = "Fill the note field"
    SUBMIT = "Submit once to the separate receipt origin"


@dataclass(frozen=True)
class Proposal:
    step: Step
    url: str
    note: str = field(repr=False)
    expires: float


class BrowserGate(ApprovalGate):
    def __init__(self, note: str, stopped: Event, clock: Callable[[], float] = monotonic):
        super().__init__(stopped, clock)
        if (
            type(note) is not str
            or not re.fullmatch(r"[A-Za-z0-9 ._-]{1,48}", note)
            or not note.strip()
        ):
            raise ValueError("Enter a short synthetic note")
        self._note = note
        self._deadline = clock() + 90
        self._index = 0
        self._active: Proposal | None = None
        self._used = False
        self._failed = False

    def check(self) -> None:
        if self._failed or self._stop.is_set() or self._clock() >= self._deadline:
            raise Denied
        if self._active and self._clock() >= self._active.expires:
            raise Denied

    def cancel(self) -> None:
        with self._lock:
            self._pending = self._active = None
            self._failed = True

    def authorize(self, step: Step, confirm: Callable[[Proposal], bool]) -> Proposal:
        with self._lock:
            self.check()
            if (
                self._index >= len(Step)
                or step is not tuple(Step)[self._index]
                or self._pending is not None
                or self._active is not None
            ):
                raise Denied
            review = Proposal(
                step,
                RECEIPT if step is Step.SUBMIT else FORM,
                "" if step is Step.OPEN else self._note,
                min(self._deadline, self._clock() + 30),
            )
            self._pending = review
        log.info("step_proposed")
        if confirm(review) is not True:
            self.cancel()
            raise Denied
        with self._lock:
            self._consume(review, review.expires)
            self._active = review
            self._used = False
        log.info("step_approved")
        return review

    def admit(self, method: str, url: str, body: bytes | None) -> Step:
        with self._lock:
            self.check()
            review = self._active
            if not review or self._used or url != review.url:
                self._failed = True
                raise Denied
            if (review.step is Step.OPEN and method == "GET" and body is None) or (
                review.step is Step.SUBMIT
                and method == "POST"
                and body == urlencode({"note": review.note}).encode("ascii")
            ):
                self._used = True
                return review.step
            self._failed = True
            raise Denied

    def verified(self, review: Proposal) -> None:
        with self._lock:
            self.check()
            if review is not self._active or (review.step is not Step.FILL and not self._used):
                raise Denied
            self._index += 1
            self._active = None
        log.info("step_verified")
