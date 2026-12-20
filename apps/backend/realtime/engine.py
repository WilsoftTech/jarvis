"""Bounded coordination of concurrent observation and action streams. Grants no authority."""

import asyncio
import logging
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from enum import StrEnum
from statistics import quantiles
from threading import Event
from time import monotonic
from typing import Any

log = logging.getLogger("jarvis")


class Source(StrEnum):
    SCREEN = "screen"
    AUDIO = "audio"
    REASONING = "reasoning"
    ACTION = "action"


class Discarded(Exception):
    """The observation or proposal no longer reflects the current turn."""


@dataclass(frozen=True)
class Limit:
    """Queue capacity and the oldest acceptable age in seconds."""

    capacity: int
    max_age: float

    def __post_init__(self) -> None:
        if type(self.capacity) is not int or not 1 <= self.capacity <= 64:
            raise ValueError("Capacity must be 1–64")
        if type(self.max_age) not in (int, float) or not 0 < self.max_age <= 120:
            raise ValueError("Maximum age must be within 0–120 seconds")


DEFAULT_LIMITS = {
    Source.SCREEN: Limit(2, 1.5),
    Source.AUDIO: Limit(4, 3.0),
    Source.REASONING: Limit(2, 10.0),
    Source.ACTION: Limit(1, 2.0),
}


@dataclass(frozen=True)
class Observation:
    source: Source
    epoch: int
    sequence: int
    captured: float
    payload: object = field(repr=False, compare=False)


@dataclass(frozen=True)
class Proposal:
    """An action awaiting dispatch. Bound to one epoch and one fresh observation."""

    sequence: int
    epoch: int
    created: float
    basis: Observation
    payload: object = field(repr=False, compare=False)


@dataclass
class Stats:
    published: int = 0
    delivered: int = 0
    overflow: int = 0
    superseded: int = 0
    stale: int = 0
    interrupted: int = 0
    latency: deque = field(default_factory=lambda: deque(maxlen=4096))

    def summary(self) -> dict:
        values = sorted(self.latency)
        report = {
            key: getattr(self, key)
            for key in (
                "published",
                "delivered",
                "overflow",
                "superseded",
                "stale",
                "interrupted",
            )
        }
        if values:
            cuts = quantiles(values, n=20, method="inclusive") if len(values) > 1 else values * 19
            report.update(
                p50_ms=round(cuts[9] * 1000, 1),
                p95_ms=round(cuts[18] * 1000, 1),
                max_ms=round(values[-1] * 1000, 1),
            )
        return report


class Engine:
    """Single event loop coordinator. Interruption advances the epoch and drops older work."""

    def __init__(
        self,
        limits: dict[Source, Limit] | None = None,
        *,
        clock: Callable[[], float] = monotonic,
        max_tasks: int = 8,
    ):
        self._limits = {**DEFAULT_LIMITS, **(limits or {})}
        if set(self._limits) != set(Source) or not all(
            type(limit) is Limit for limit in self._limits.values()
        ):
            raise ValueError("Unsupported limits")
        if type(max_tasks) is not int or not 1 <= max_tasks <= 32:
            raise ValueError("Task limit must be 1–32")
        self._clock = clock
        self._max_tasks = max_tasks
        self.epoch = 0
        self._sequence = 0
        self._queues = {source: deque() for source in Source if source is not Source.ACTION}
        self._signals = {source: asyncio.Event() for source in self._queues}
        self._removed = {source: asyncio.Event() for source in self._queues}
        self._pending: dict[int, Proposal] = {}
        self._tasks: set[asyncio.Task] = set()
        self._dispatching: dict[asyncio.Future, Event] = {}
        self._hooks: list[Callable[[], None]] = []
        self.stats = {source: Stats() for source in Source}
        self.interruptions: list[float] = []

    def _next_sequence(self) -> int:
        self._sequence += 1
        return self._sequence

    def _check(self, item: Observation | Proposal, source: Source, since: float) -> bool:
        """Count and reject items from an earlier epoch or older than the source limit."""
        if item.epoch != self.epoch:
            self.stats[source].interrupted += 1
            return False
        if self._clock() - since > self._limits[source].max_age:
            self.stats[source].stale += 1
            return False
        return True

    def fresh(self, observation: Observation) -> bool:
        return observation.epoch == self.epoch and (
            self._clock() - observation.captured <= self._limits[observation.source].max_age
        )

    def observe(
        self,
        source: Source,
        payload: object,
        *,
        captured: float | None = None,
        epoch: int | None = None,
    ) -> Observation | None:
        """Queue one observation. Results derived from an older epoch or input are dropped."""
        if type(source) is not Source or source is Source.ACTION:
            raise ValueError("Unsupported source")
        now = self._clock()
        captured = now if captured is None else captured
        if captured > now:
            raise ValueError("Observation from the future")
        item = Observation(
            source,
            self.epoch if epoch is None else epoch,
            self._next_sequence(),
            captured,
            payload,
        )
        self.stats[source].published += 1
        if not self._check(item, source, captured):
            return None
        queue = self._queues[source]
        if len(queue) >= self._limits[source].capacity:
            queue.popleft()
            self._removed[source].set()
            self.stats[source].overflow += 1
        queue.append(item)
        self._signals[source].set()
        return item

    async def wait_removed(self, item: Observation) -> None:
        """Let a pull source pause until delivery or discard. This is not approval."""
        queue = self._queues[item.source]
        removed = self._removed[item.source]
        while any(entry is item for entry in queue):
            removed.clear()
            await removed.wait()

    def _deliver(self, item: Observation) -> Observation:
        stats = self.stats[item.source]
        stats.delivered += 1
        stats.latency.append(self._clock() - item.captured)
        return item

    async def next(self, source: Source) -> Observation:
        """Wait for the oldest fresh observation from one source."""
        queue = self._queues[source]
        while True:
            while queue:
                item = queue.popleft()
                self._removed[source].set()
                if self._check(item, source, item.captured):
                    return self._deliver(item)
            self._signals[source].clear()
            await self._signals[source].wait()

    def latest(self, source: Source) -> Observation | None:
        """Take the newest fresh observation without waiting. Older ones are superseded."""
        queue = self._queues[source]
        while queue:
            item = queue.pop()
            self._removed[source].set()
            if self._check(item, source, item.captured):
                self.stats[source].superseded += len(queue)
                queue.clear()
                return self._deliver(item)
        return None

    def spawn(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task:
        """Track a cancellable worker. Interruption cancels every tracked worker."""
        if len(self._tasks) >= self._max_tasks:
            work.close()
            raise RuntimeError("Worker limit reached")
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def on_interrupt(self, hook: Callable[[], None]) -> Callable[[], None]:
        """Register a synchronous cancellation, such as ApprovalGate.cancel. Returns removal."""
        self._hooks.append(hook)

        def remove() -> None:
            if hook in self._hooks:
                self._hooks.remove(hook)

        return remove

    def propose(self, payload: object, basis: Observation) -> Proposal:
        """Hold one action proposal. The basis must still be fresh."""
        stats = self.stats[Source.ACTION]
        stats.published += 1
        if basis.epoch != self.epoch:
            stats.interrupted += 1
            raise Discarded
        if not self.fresh(basis):
            stats.stale += 1
            raise Discarded
        if len(self._pending) >= self._limits[Source.ACTION].capacity:
            stats.overflow += 1
            raise RuntimeError("Action pending")
        proposal = Proposal(self._next_sequence(), self.epoch, self._clock(), basis, payload)
        self._pending[proposal.sequence] = proposal
        return proposal

    def withdraw(self, proposal: Proposal) -> None:
        self._pending.pop(proposal.sequence, None)

    def _claim(self, proposal: Proposal) -> None:
        """Consume a proposal only if its epoch, age and observation are all still current."""
        if self._pending.pop(proposal.sequence, None) is not proposal:
            raise Discarded
        if not self._check(proposal, Source.ACTION, proposal.created):
            raise Discarded
        if not self.fresh(proposal.basis):
            self.stats[Source.ACTION].stale += 1
            raise Discarded

    async def dispatch(self, proposal: Proposal, perform: Callable[[Event], object]) -> object:
        """Run one blocking dispatch after final checks.

        perform receives an abort event that interruption sets. It must check the event
        between effects. Effects already delivered cannot be recalled.
        """
        self._claim(proposal)
        stats = self.stats[Source.ACTION]
        stats.delivered += 1
        stats.latency.append(self._clock() - proposal.basis.captured)
        abort = Event()
        work = asyncio.ensure_future(asyncio.to_thread(perform, abort))
        self._dispatching[work] = abort
        work.add_done_callback(self._settled)
        return await asyncio.shield(work)

    def _settled(self, work: asyncio.Future) -> None:
        self._dispatching.pop(work, None)
        if not work.cancelled():
            work.exception()  # Retrieved here when the awaiting caller was cancelled.

    async def interrupt(self, *, grace: float = 5.0) -> float:
        """Advance the epoch, drop queued and pending work and wait for workers to stop."""
        started = self._clock()
        self.epoch += 1
        for source, queue in self._queues.items():
            self.stats[source].interrupted += len(queue)
            queue.clear()
            self._removed[source].set()
        self.stats[Source.ACTION].interrupted += len(self._pending)
        self._pending.clear()
        # Abort running dispatches first. A hook such as ApprovalGate.cancel may wait for
        # the lock that a running dispatch holds until it notices the abort.
        for abort in self._dispatching.values():
            abort.set()
        for hook in list(self._hooks):
            hook()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        waiting = tasks + list(self._dispatching)
        if waiting:
            _, running = await asyncio.wait(waiting, timeout=grace)
            if running:
                raise RuntimeError("Workers did not stop")
        elapsed = self._clock() - started
        self.interruptions.append(elapsed)
        log.info("realtime_interrupted")
        return elapsed

    def report(self) -> dict:
        return {
            "epoch": self.epoch,
            "pending_actions": len(self._pending),
            "active_workers": len(self._tasks),
            "active_dispatches": len(self._dispatching),
            "interrupt_ms": [round(value * 1000, 1) for value in self.interruptions],
            **{source.value: self.stats[source].summary() for source in Source},
        }
