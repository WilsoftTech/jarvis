"""Run one Engine on a private loop thread for synchronous callers such as Tk panels."""

import asyncio
import concurrent.futures
from collections.abc import Callable
from threading import Event, Thread

from .engine import Engine, Observation, Proposal, Source

CALL_SECONDS = 5
DISPATCH_SECONDS = 10


class Coordinator:
    """Thread-safe facade. Engine state is touched only on the private loop."""

    def __init__(self, factory: Callable[[], Engine] = Engine):
        self._loop = asyncio.new_event_loop()
        self._thread = Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self.engine = self._call(factory)

    def _call(self, fn: Callable[[], object]):
        async def call():
            return fn()

        return asyncio.run_coroutine_threadsafe(call(), self._loop).result(CALL_SECONDS)

    @property
    def epoch(self) -> int:
        return self.engine.epoch

    def observe(self, source: Source, payload: object) -> Observation | None:
        return self._call(lambda: self.engine.observe(source, payload))

    def propose(self, payload: object, basis: Observation) -> Proposal:
        return self._call(lambda: self.engine.propose(payload, basis))

    def watch(self, hook: Callable[[], None]) -> Callable[[], None]:
        """Run hook on interruption. Returns a thread-safe removal."""
        remove = self._call(lambda: self.engine.on_interrupt(hook))
        return lambda: self._call(remove)

    def dispatch(self, proposal: Proposal, perform: Callable[[Event], object]) -> object:
        future = asyncio.run_coroutine_threadsafe(
            self.engine.dispatch(proposal, perform), self._loop
        )
        try:
            return future.result(DISPATCH_SECONDS)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise TimeoutError from None

    def interrupt(self) -> concurrent.futures.Future:
        """Safe from any thread, including a UI callback. Does not block."""
        return asyncio.run_coroutine_threadsafe(self.engine.interrupt(), self._loop)

    def close(self) -> None:
        if self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(2)
        if not self._thread.is_alive():
            self._loop.close()
