"""Open a disposable Windows pad. Real pointer movement requires --move-pointer."""

import argparse
import atexit
import ctypes as ct
import shutil
import subprocess
import tempfile as _tempfile
from ctypes import wintypes as w
from pathlib import Path

from apps.backend.control.gate import Action, Denied, Gate
from apps.backend.control.windows import EmergencyStop, WindowsPad, _api, _message, _pid

# A private shared stop. These fixtures never latch the checkout's data/emergency.stop.
FLAG = Path(_tempfile.mkdtemp(prefix="jarvis-stop-")) / "emergency.stop"
atexit.register(shutil.rmtree, FLAG.parent, True)


def expect_denied(callback):
    try:
        callback()
    except Denied:
        return
    raise AssertionError("Expected denial")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--move-pointer", action="store_true", help="Include real pointer motion")
    options = parser.parse_args()
    ct.windll.user32.SetProcessDPIAware()
    stop = EmergencyStop(FLAG)
    stop.start()
    pad = WindowsPad()
    gate = Gate(pad, stop.stopped)

    def run(action: Action, text: str = "") -> None:
        gate.approve_once(gate.review(action, text))
        print(action.value, "verified", flush=True)

    try:
        expect_denied(lambda: gate.review(Action.CLICK))
        run(Action.LAUNCH)
        foreign = Gate(WindowsPad(), stop.stopped)
        expect_denied(lambda: foreign.approve_once(gate.review(Action.CLICK)))
        expect_denied(lambda: foreign.review(Action.CLICK))
        print("Foreign session rejected")
        if options.move_pointer:
            run(Action.MOVE)
        run(Action.CLICK)
        run(Action.TYPE, "Synthetic")
        run(Action.DOWN)
        run(Action.UP)
        stale = gate.review(Action.CLICK)
        other = Gate(pad, stop.stopped)
        other.approve_once(other.review(Action.MAXIMIZE))
        expect_denied(lambda: gate.approve_once(stale))
        print("Maximize and stale target denial verified")
        run(Action.RESTORE)
        edit = pad.resolve(Action.TYPE)
        before = _message(edit.control, 0xE)
        post = _api("PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
        perform = pad.perform

        def interrupt(*args):
            perform(*args)
            # Exercise the actual listener without injecting a global shortcut.
            if not post(stop.thread.native_id, 0x312, 1, 0x770003):
                raise RuntimeError("Could not post test hotkey")
            if not stop.stopped.wait(1):
                raise RuntimeError("Stop failed")
            if not FLAG.exists():
                raise RuntimeError("The hotkey did not latch the shared stop")

        pad.perform = interrupt
        expect_denied(lambda: run(Action.TYPE, "Interrupted"))
        if _message(edit.control, 0xE) != before + 1:
            raise AssertionError("Expected exactly one character")
        expect_denied(lambda: gate.review(Action.CLICK))
        print("Emergency interruption and lockout verified")
    finally:
        stop.close()
        if pad._child and pad._child.poll() is None:
            try:
                window = pad.resolve(Action.CLICK).window
                if _pid(window) == pad._child.pid:
                    _message(window, 0x10)  # close only this disposable test window
                    pad._child.wait(2)
            except (Denied, subprocess.TimeoutExpired):
                if pad._child.poll() is None:
                    pad._child.terminate()
                    pad._child.wait(2)


if __name__ == "__main__":
    main()
