"""Async adapters over existing bounded workers. No capture consent or microphone is implied."""

import asyncio
from time import monotonic

from ..perception.session import WORKER_SECONDS, Worker
from ..voice.session import recognized
from ..voice.windows import operate


async def await_worker(request: dict, *, factory=Worker, poll: float = 0.02) -> dict:
    """Run one perception worker and kill it if the awaiting task is cancelled."""
    worker = factory(request)
    deadline = monotonic() + WORKER_SECONDS
    try:
        while worker.thread.is_alive():
            if monotonic() >= deadline:
                raise TimeoutError
            await asyncio.sleep(poll)
        result = worker.result
        if type(result) is not dict or "error" in result:
            raise OSError("Worker unavailable")
        return result
    finally:
        if worker.thread.is_alive():
            worker.cancel()


async def display_layout(*, factory=Worker) -> list[dict]:
    """Display geometry only. Reads no window content and needs no target selection."""
    result = await await_worker({"action": "displays", "picker": 0}, factory=factory)
    displays = result.get("displays")
    if type(displays) is not list or not displays:
        raise OSError("No displays")
    return displays


async def synthetic_command(phrase: str, *, speech=operate) -> str:
    """Recognize synthesized audio in memory with the fixed command grammar. No microphone."""
    result = await speech("command", lambda: None, fixture=phrase)
    return recognized(result, 0.65)
