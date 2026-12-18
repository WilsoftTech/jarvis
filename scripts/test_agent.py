"""Opt-in Windows fixture. Authorizes only a fixed task on a disposable child."""

import atexit
import ctypes
import shutil
import subprocess
import tempfile as _tempfile
from pathlib import Path
from unittest.mock import patch

from apps.backend.agent.task import Goal, Outcome, Result, Task, plan
from apps.backend.control import windows
from apps.backend.control.gate import Action, Denied, Review
from apps.backend.core.logging import configure_logging

# A private shared stop. These fixtures never latch the checkout's data/emergency.stop.
FLAG = Path(_tempfile.mkdtemp(prefix="jarvis-stop-")) / "emergency.stop"
atexit.register(shutil.rmtree, FLAG.parent, True)


def main() -> None:
    ctypes.windll.user32.SetProcessDPIAware()
    configure_logging("INFO")
    goal = Goal("Synthetic", inspect_scroll=True)
    steps = plan(goal)
    stop = windows.EmergencyStop(FLAG)
    stop.start()
    pad = windows.WindowsPad()
    send = windows._message
    delivered = 0
    interrupted = False
    before = None

    def approve(review: Review, index: int, expires: float) -> bool:
        nonlocal before
        if review.action != steps[index - 1] or review.text != (
            goal.note if review.action is Action.TYPE else ""
        ):
            return False
        if index == 1:
            return review.target is None
        if not pad._child or review.target.pid != pad._child.pid:
            return False
        if index == 2:
            before = send(review.target.control, 0xE)
        return True

    def simulate_lost_read(hwnd, msg, *args):
        nonlocal delivered, interrupted
        if msg == 0xE and delivered == 1 and not interrupted:
            interrupted = True
            raise Denied
        result = send(hwnd, msg, *args)
        if msg == 0x102:
            delivered += 1
        return result

    try:
        with patch.object(windows, "_message", simulate_lost_read):
            result = Task(pad, stop.stopped).run(goal, approve)
        if result != Result(Outcome.COMPLETED, 5) or not interrupted or delivered != len(goal.note):
            raise RuntimeError("Task or recovery failed")
        if send(pad.resolve(Action.TYPE).control, 0xE) != before + len(goal.note):
            raise RuntimeError("Unexpected editor length")
        if send(pad.resolve(Action.CLICK).control, 0xF0) != 1:
            raise RuntimeError("Unexpected checkbox state")
        print("Five steps verified. One lost read recovered. No character replay.")
    finally:
        stop.close()
        if pad._child and pad._child.poll() is None:
            try:
                window = pad.resolve(Action.CLICK).window
                if windows._pid(window) == pad._child.pid:
                    send(window, 0x10)
                    pad._child.wait(2)
            except (Denied, subprocess.TimeoutExpired):
                if pad._child.poll() is None:
                    pad._child.terminate()
                    pad._child.wait(2)


if __name__ == "__main__":
    main()
