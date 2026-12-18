"""One emergency stop for every JARVIS process in this checkout.

Triggering creates `data/emergency.stop`. While that entry exists, gates refuse new
dispatch and processes refuse to start work. Each running process watches for it, sets its
own stop latch within `POLL` seconds and cancels its workers. The stop survives restarts
until the operator clears it at an interactive terminal. Nothing clears it automatically.

Any entry at the path counts as a stop, and a path that cannot be inspected counts as one
too, so failures fail closed. Local programs that can write the data folder are trusted.

Usage: python -m apps.backend.emergency stop | status | clear
"""

import asyncio
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread
from typing import Self

from .core.config import DEFAULT_FILE

DEFAULT_FLAG = DEFAULT_FILE.parent / "data" / "emergency.stop"
POLL = 0.05
EXIT_STOPPED = 6
log = logging.getLogger("jarvis")


MESSAGE = (
    "The JARVIS emergency stop is latched. Check for partial effects, then run "
    "python -m apps.backend.emergency clear."
)


class EmergencyActive(Exception):
    """The shared emergency stop is latched. Clear it before starting work."""


def _flag(path: Path | None) -> Path:
    return Path(DEFAULT_FLAG if path is None else path)


def active(path: Path | None = None) -> bool:
    path = _flag(path)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def trigger(path: Path | None = None) -> bool:
    """Latch the shared stop. False if it could not be recorded on disk."""
    path = _flag(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(descriptor)
    except OSError:
        return active(path)
    log.info("emergency_stop_triggered")
    return True


def clear(path: Path | None = None) -> bool:
    path = _flag(path)
    try:
        os.unlink(path)
    except OSError:
        return False
    log.info("emergency_stop_cleared")
    return True


def require_clear(path: Path | None = None) -> None:
    if active(path):
        raise EmergencyActive


async def guarded(awaitable, path: Path | None = None, *, poll: float = POLL):
    """Await work, cancelling it and raising EmergencyActive if the shared stop latches."""
    task = asyncio.ensure_future(awaitable)
    try:
        while True:
            if active(path):
                raise EmergencyActive
            done, _ = await asyncio.wait({task}, timeout=poll)
            if done:
                return task.result()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class SharedStop:
    """Links one process's stop latch to the shared stop.

    The watcher only reads the shared stop. A local latch does not spread to other processes
    unless `emergency()` is called, so closing a panel or declining a review stays local.
    """

    def __init__(
        self,
        local: Event,
        path: Path | None = None,
        *,
        poll: float = POLL,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self.local = local
        self.path = _flag(path)
        self.poll = poll
        self.on_stop = on_stop
        self._closed = Event()
        self._fired = Event()
        self._thread = Thread(target=self._watch, name="jarvis-emergency", daemon=True)

    def start(self) -> Self:
        """Start watching. Raises EmergencyActive, with the local latch set, if already stopped."""
        if active(self.path):
            self._fire()
            raise EmergencyActive
        self._thread.start()
        return self

    def emergency(self) -> None:
        """Stop this process now and every other JARVIS process through the shared stop."""
        trigger(self.path)
        self._fire()

    def _fire(self) -> None:
        self.local.set()
        if self._fired.is_set():
            return
        self._fired.set()
        if self.on_stop is not None:
            try:
                self.on_stop()
            except Exception:  # noqa: BLE001 - cancellation must not break the latch
                log.info("emergency_stop_triggered")

    def _watch(self) -> None:
        while not self._closed.wait(self.poll):
            if active(self.path):
                self._fire()
                return

    def close(self) -> None:
        self._closed.set()
        if self._thread.is_alive():
            self._thread.join(1)

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.close()


def main(arguments: list[str] | None = None, path: Path | None = None) -> int:
    from .core.logging import configure_logging

    configure_logging("WARNING")
    arguments = sys.argv[1:] if arguments is None else arguments
    path = _flag(path)
    command = arguments[0] if len(arguments) == 1 else ""
    if command == "stop":
        if not trigger(path):
            print("The stop could not be recorded. Close JARVIS windows now.", file=sys.stderr)
            return 1
        print("Emergency stop latched. Every JARVIS process stops and stays stopped until cleared.")
        return 0
    if command == "status":
        print("Emergency stop is latched." if active(path) else "Emergency stop is clear.")
        return EXIT_STOPPED if active(path) else 0
    if command == "clear":
        if not active(path):
            print("Emergency stop is already clear.")
            return 0
        print("Clearing allows JARVIS processes to start work again. Check partial effects first.")
        if not sys.stdin.isatty():
            print("Clearing needs an interactive terminal. Still stopped.", file=sys.stderr)
            return EXIT_STOPPED
        try:
            answer = input("Type CLEAR to clear the emergency stop: ")
        except EOFError:
            answer = ""
        if answer.strip() != "CLEAR" or not clear(path):
            print("Still stopped.", file=sys.stderr)
            return EXIT_STOPPED
        print("Emergency stop cleared.")
        return 0
    print("Usage: python -m apps.backend.emergency stop | status | clear", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
