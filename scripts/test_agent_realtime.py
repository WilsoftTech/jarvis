"""Opt-in Windows fixture. Interrupts a coordinated task on disposable practice pads.

Approves only the fixed synthetic plan. Interruption happens after a few characters reach
the editor. A second task on a new pad checks that interruption did not latch the stop.
"""

import atexit
import ctypes
import shutil
import subprocess
import tempfile as _tempfile
from pathlib import Path
from time import monotonic, perf_counter, sleep

from apps.backend.agent.task import Goal, Outcome, Result, Task, plan
from apps.backend.control import windows
from apps.backend.control.gate import Action, Denied, Review
from apps.backend.core.logging import configure_logging
from apps.backend.realtime.coordinator import Coordinator
from apps.backend.realtime.engine import Source

# A private shared stop. These fixtures never latch the checkout's data/emergency.stop.
FLAG = Path(_tempfile.mkdtemp(prefix="jarvis-stop-")) / "emergency.stop"
atexit.register(shutil.rmtree, FLAG.parent, True)

NOTE = "Synthetic interruption check"
INTERRUPT_AFTER = 4


def close(pad: windows.WindowsPad) -> None:
    if pad._child and pad._child.poll() is None:
        try:
            window = pad.resolve(Action.CLICK).window
            if windows._pid(window) == pad._child.pid:
                windows._message(window, 0x10)  # close only this disposable test window
                pad._child.wait(2)
        except (Denied, subprocess.TimeoutExpired):
            if pad._child.poll() is None:
                pad._child.terminate()
                pad._child.wait(2)


def approver(goal: Goal, pad: windows.WindowsPad):
    steps = plan(goal)

    def approve(review: Review, index: int, expires: float) -> bool:
        if review.action != steps[index - 1]:
            return False
        if index == 1:
            return review.target is None
        return bool(pad._child) and review.target.pid == pad._child.pid

    return approve


def main() -> None:
    ctypes.windll.user32.SetProcessDPIAware()
    configure_logging("INFO")
    stop = windows.EmergencyStop(FLAG)
    stop.start()
    coordinator = Coordinator()
    pads = [windows.WindowsPad(), windows.WindowsPad()]
    send = windows._message
    typed = 0
    timing = {}
    try:
        first = pads[0]
        goal = Goal(NOTE, toggle=False)
        perform = first.perform

        def interrupt_while_typing(action, target, char, check):
            nonlocal typed
            if action is Action.TYPE and typed == 0:
                timing["before"] = send(target.control, 0xE)  # the pad starts with sample text
            perform(action, target, char, check)
            if action is not Action.TYPE:
                return
            typed += 1
            if typed == INTERRUPT_AFTER:
                epoch = coordinator.epoch
                timing["start"] = perf_counter()
                timing["future"] = coordinator.interrupt()
                until = monotonic() + 2
                while coordinator.epoch == epoch and monotonic() < until:
                    sleep(0.002)

        first.perform = interrupt_while_typing
        result = Task(first, stop.stopped, coordinator=coordinator).run(goal, approver(goal, first))
        timing["future"].result(5)
        quiet = round(1000 * (perf_counter() - timing["start"]), 1)
        added = send(first.resolve(Action.TYPE).control, 0xE) - timing["before"]
        if result != Result(Outcome.INTERRUPTED, 1):
            raise RuntimeError(f"Unexpected outcome {result}")
        if not INTERRUPT_AFTER <= typed < len(NOTE) or added != typed:
            raise RuntimeError("Typing was not stopped between characters")
        if stop.stopped.is_set():
            raise RuntimeError("Interruption latched the emergency stop")
        print(
            f"Interrupted after {typed} of {len(NOTE)} characters in {quiet} ms. "
            "Editor length matches deliveries. Stop not latched."
        )

        second = pads[1]
        goal = Goal("Resumed", toggle=True)
        result = Task(second, stop.stopped, coordinator=coordinator).run(
            goal, approver(goal, second)
        )
        if result != Result(Outcome.COMPLETED, 3):
            raise RuntimeError(f"New task after interruption failed: {result}")
        if send(second.resolve(Action.CLICK).control, 0xF0) != 1:
            raise RuntimeError("Unexpected checkbox state")
        delivered = coordinator.engine.stats[Source.ACTION].delivered
        print(f"New task completed on a fresh pad. {delivered} engine dispatches in total.")
    finally:
        stop.close()
        coordinator.close()
        for pad in pads:
            close(pad)


if __name__ == "__main__":
    main()
