"""Async adapters over existing bounded workers. No capture consent or microphone is implied."""

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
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


async def _samples(phrase: str | None) -> AsyncIterator[dict]:
    """One private, request-driven process per stream. Never opens a device."""
    if phrase is None:
        args = [sys.executable, "-I", "-S", "-B", str(Path(__file__).with_name("geometry.py"))]
        request = b"displays\n"
    else:
        if phrase not in ("hello", "what time is it", "what is the date", "help", "cancel"):
            raise ValueError("Expected a fixed command")
        request = (phrase + "\n").encode()
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        args = [
            str(shell),
            "-NoProfile",
            "-NonInteractive",
            "-MTA",
            "-ExecutionPolicy",
            "RemoteSigned",
            "-File",
            str(Path(__file__).resolve().parents[1] / "voice/speech.ps1"),
            "-CommandStream",
        ]
    child = await asyncio.create_subprocess_exec(
        *args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        limit=16384,
        env={k: v for k, v in os.environ.items() if k.upper() != "JARVIS_API_TOKEN"},
    )
    try:
        assert child.stdin and child.stdout
        while True:
            async with asyncio.timeout(WORKER_SECONDS if phrase is None else 16):
                child.stdin.write(request)
                await child.stdin.drain()
                if phrase is not None:
                    ready = json.loads(await child.stdout.readline())
                    if type(ready) is not dict or ready.get("ready") is not True:
                        raise OSError("Speech worker unavailable")
                result = json.loads(await child.stdout.readline())
                if type(result) is not dict or "error" in result:
                    raise OSError("Stream unavailable")
            yield result
    except (ValueError, OSError):
        raise OSError("Stream unavailable") from None
    finally:
        if child.stdin:
            child.stdin.close()
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
        await child.wait()


async def layouts() -> AsyncIterator[list[dict]]:
    """Read geometry at most ten times a second without window access."""
    async with aclosing(_samples(None)) as stream:
        async for result in stream:
            displays = result.get("displays")
            if (
                not isinstance(displays, list)
                or not displays
                or not all(
                    isinstance(item, dict)
                    and set(item) == {"primary", "x", "y", "width", "height"}
                    and type(item.get("primary")) is bool
                    and all(type(item.get(k)) is int for k in ("x", "y", "width", "height"))
                    and item["width"] > 0
                    and item["height"] > 0
                    for item in displays
                )
            ):
                raise OSError("Invalid layout")
            yield displays
            await asyncio.sleep(0.1)


async def synthetic_commands(phrase: str) -> AsyncIterator[str]:
    """Synthesize and recognize each sample afresh with the fixed grammar."""
    if type(phrase) is not str:
        raise ValueError("Expected a fixed command")
    async with aclosing(_samples(phrase)) as stream:
        async for result in stream:
            yield recognized(result, 0.65)
