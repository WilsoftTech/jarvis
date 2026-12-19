"""One-time approval bound to the exact effect, rechecked against fresh state before dispatch.

A review carries a digest of everything the effect depends on: operation, target, argument
hashes and the current state of the target. Immediately before dispatch the caller rebuilds
that binding from fresh state. Any difference, an expired review, a second use or the stop
latch denies the effect.
"""

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event
from time import monotonic
from typing import TypeVar

from ..control.gate import ApprovalGate, Denied

REVIEW_SECONDS = 30
log = logging.getLogger("jarvis")
T = TypeVar("T")


class OutOfScope(Denied):
    """The target is outside the approved workspace or connector scope."""


class Declined(Denied):
    """The operator did not approve this review."""


class Unsupported(ValueError):
    """The input is valid but this tool cannot handle it safely. Message is safe to show."""


class Operation(StrEnum):
    WRITE = "Write file"
    DELETE = "Delete file"
    UNDO = "Undo change"
    CALL = "Call connector tool"
    SCHEDULE = "Allow background job"
    REGISTER = "Allow app control"


@dataclass(frozen=True)
class Review:
    operation: Operation
    summary: str
    digest: str
    expires: float
    preview: str = field(repr=False)


Approver = Callable[[Review], bool]


def binding_digest(binding: dict) -> str:
    """Canonical JSON digest. Bindings hold hashes and names, never file content."""
    encoded = json.dumps(binding, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


class ToolGate(ApprovalGate):
    def __init__(self, stopped: Event | None = None, clock: Callable[[], float] = monotonic):
        super().__init__(stopped if stopped is not None else Event(), clock)

    @property
    def stopped(self) -> Event:
        return self._stop

    def review(self, operation: Operation, binding: dict, summary: str, preview: str) -> Review:
        with self._lock:
            self._pending = None
            if self._stop.is_set() or type(operation) is not Operation:
                raise Denied
            self._pending = Review(
                operation,
                summary,
                binding_digest(binding),
                self._clock() + REVIEW_SECONDS,
                preview,
            )
            return self._pending

    def authorize(
        self,
        operation: Operation,
        binding: Callable[[], dict],
        summary: str,
        preview: str,
        approve: Approver,
        effect: Callable[[], T],
    ) -> T:
        """Review, ask once, then rebuild the binding and dispatch only if nothing changed."""
        review = self.review(operation, binding(), summary, preview)
        try:
            accepted = approve(review) is True
        except Exception:  # noqa: BLE001 - an approver failure is a refusal
            accepted = False
        if not accepted:
            self.cancel()
            log.info("tool_declined")
            raise Declined
        with self._lock:
            try:
                self._consume(review, review.expires)
                try:
                    current = binding_digest(binding())
                except Denied:
                    raise
                except Exception:  # noqa: BLE001 - a target that cannot be rechecked is stale
                    raise Denied from None
                if current != review.digest:
                    raise Denied
            except Denied:
                log.info("tool_denied")
                raise
            result = effect()
        log.info("tool_applied")
        return result
