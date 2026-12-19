"""One application-control task over private pipes. Started only by the desktop assistant.

stdin: `plan <request>` once, then `approve <n>` or `decline <n>` for the step under review.
Closing stdin cancels the task. stdout carries one event per line:

    stage planning
    step <n> <description>            the whole plan, before anything runs
    review <n> <description>          step n is waiting for the operator's decision
    result <n> ok|failed|declined <text>
    done <text> | notice <text>       the task ended

Every step needs its own approval, expires after 30 seconds and is rechecked before it runs.
Declining, a refusal, a failure, Ctrl+Alt+F8 or the shared stop end the whole task. Model
output and window content never approve anything. Nothing here logs request or window text.
"""

import asyncio
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import BinaryIO

from .. import emergency
from ..control.gate import Denied
from .driver import Driver, Refused
from .gate import REVIEW_SECONDS, StepGate
from .planner import plan
from .registry import DEFAULT_REGISTRY, AppsUnavailable, load
from .steps import PlanRejected, describe

LINE_BYTES = 2048
REVIEW_CHARS = 1000
TASK_SECONDS = 300
log = logging.getLogger("jarvis")
NOTICE = "Register one at a terminal: python -m apps.backend.hands register notepad"


def clean(text: str, limit: int = 300) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:limit]


def first_request(line: bytes) -> str:
    if not line.endswith(b"\n") or len(line) > LINE_BYTES:
        raise ValueError
    kind, _, text = line[:-1].decode("utf-8").partition(" ")
    if kind != "plan" or not text.strip() or not text.isprintable():
        raise ValueError
    return text


class Decisions:
    """Operator decisions from stdin. End of input cancels the task."""

    def __init__(self, source: BinaryIO, abort: Event):
        self.queue: Queue[tuple[str, int]] = Queue()
        self.abort = abort
        Thread(target=self._read, args=(source,), daemon=True).start()

    def _read(self, source: BinaryIO) -> None:
        while line := source.readline(64):
            word, _, number = line.decode("ascii", "replace").strip().partition(" ")
            if word in ("approve", "decline") and number.isdigit():
                self.queue.put((word, int(number)))
        self.abort.set()

    def wait(self, index: int, stopped: Event, seconds: float) -> bool:
        """True only for an approval of this step before expiry, stop or cancellation."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and not stopped.is_set() and not self.abort.is_set():
            try:
                word, number = self.queue.get(timeout=0.05)
            except Empty:
                continue
            if number == index:
                return word == "approve"
        return False


async def _planned(provider, request: str, apps, abort: Event, stopped: Event, flag):
    work = asyncio.ensure_future(emergency.guarded(plan(provider, request, apps), flag))
    while not work.done():
        if abort.is_set() or stopped.is_set():
            work.cancel()
            break
        await asyncio.sleep(0.05)
    return await work


def run(
    source: BinaryIO,
    sink: BinaryIO,
    *,
    provider,
    stop_factory: Callable[[Path | None], object],
    host_factory: Callable[[], object],
    registry: Path = DEFAULT_REGISTRY,
    flag: Path | None = None,
    driver_options: dict | None = None,
) -> None:
    emergency.require_clear(flag)
    request = first_request(source.readline(LINE_BYTES))

    def emit(*parts: object) -> None:
        sink.write((" ".join(str(p) for p in parts) + "\n").encode())
        sink.flush()

    try:
        apps = load(registry)
    except AppsUnavailable:
        emit("notice", "The app registry could not be read, so nothing will run.")
        return
    if not apps:
        emit("notice", "No apps are registered for control. " + NOTICE)
        return
    hotkey = stop_factory(flag)
    try:
        hotkey.start()
    except (Denied, emergency.EmergencyActive):
        emit("notice", "Ctrl+Alt+F8 is held by another JARVIS panel. Close it, then try again.")
        return
    stopped: Event = hotkey.stopped
    abort = Event()
    decisions = Decisions(source, abort)
    host = None
    log.info("app_task_started")
    try:
        emit("stage", "planning")
        try:
            steps = asyncio.run(_planned(provider, request, apps, abort, stopped, flag))
        except PlanRejected as exc:
            emit("notice", "No plan: " + str(exc))
            return
        except (asyncio.CancelledError, emergency.EmergencyActive):
            emit("notice", "Stopped before a plan was made.")
            return
        except Exception:  # noqa: BLE001 - any model failure means no plan, never a guess
            emit("notice", "The local model did not return a plan. Check Ollama and try again.")
            return
        if not steps:
            emit("notice", "JARVIS found no steps it can take for that with the registered apps.")
            return
        for index, step in enumerate(steps, 1):
            emit("step", index, clean(describe(step, apps)))
        host = host_factory()
        driver = Driver(host, apps, **(driver_options or {}))
        gate = StepGate(driver, stopped)
        task_deadline = time.monotonic() + TASK_SECONDS
        for index, step in enumerate(steps, 1):
            if stopped.is_set() or abort.is_set():
                break
            try:
                review = gate.review(index, step)
            except Refused as exc:
                log.info("app_step_refused")
                emit("result", index, "failed", clean(exc.message))
                emit("done", "Stopped: that step could not be prepared. Later steps did not run.")
                return
            target = review.target
            if target is not None and target.bounds:
                left, top, right, bottom = target.bounds
                host.call("mark", hwnd=target.hwnd, left=left, top=top, right=right,
                          bottom=bottom, label=f"Step {index} of {len(steps)} under review")  # fmt: skip
            log.info("app_step_proposed")
            # The whole text under review, never shortened: at most about 900 characters.
            emit("review", index, clean(describe(step, apps, full=True), REVIEW_CHARS))
            approved = decisions.wait(index, stopped, REVIEW_SECONDS)
            if target is not None and target.bounds:
                host.call("unmark")
            if not approved:
                gate.cancel()
                if stopped.is_set() or abort.is_set():
                    break
                log.info("app_step_declined")
                emit("result", index, "declined", "Not run.")
                emit("done", "Stopped at your request. Later steps did not run.")
                return
            try:
                message = gate.approve_once(review, abort=abort, task_deadline=task_deadline)
            except Refused as exc:
                log.info("app_step_refused")
                emit("result", index, "failed", clean(exc.message))
                emit("done", "Stopped after a failed step. Later steps did not run.")
                return
            except Denied:
                emit("result", index, "failed", "Stopped or expired before it finished.")
                break
            log.info("app_step_applied")
            emit("result", index, "ok", clean(message))
        else:
            emit("done", f"All {len(steps)} steps finished.")
            return
        emit("done", "Stopped. Check the app for partial effects.")
    finally:
        if host is not None:
            try:
                host.call("unmark")
            except Denied:
                pass
            host.close()
        hotkey.close()
        log.info("app_task_finished")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit(1)
    from ..control.windows import EmergencyStop
    from ..inference import Ollama
    from .host import Host

    try:
        run(
            sys.stdin.buffer.raw,
            sys.stdout.buffer,
            provider=Ollama(),
            stop_factory=EmergencyStop,
            host_factory=Host,
        )
    except (emergency.EmergencyActive, ValueError, OSError, Denied):
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
