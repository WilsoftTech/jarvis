"""Win32 adapter restricted to the lifetime of one child process."""

import ctypes as ct
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from ctypes import wintypes as w
from pathlib import Path
from threading import Event, Thread
from time import monotonic

from .. import emergency
from .gate import Action, Denied, Target

_user = ct.WinDLL("user32", use_last_error=True)


def _api(name, result, *args):
    fn = getattr(_user, name)
    fn.restype, fn.argtypes = result, args
    return fn


H = w.HWND
_find = _api("FindWindowExW", H, H, H, w.LPCWSTR, w.LPCWSTR)
_owner = _api("GetWindowThreadProcessId", w.DWORD, H, ct.POINTER(w.DWORD))
_item = _api("GetDlgItem", H, H, ct.c_int)
_rect = _api("GetWindowRect", w.BOOL, H, ct.POINTER(w.RECT))
_visible = _api("IsWindowVisible", w.BOOL, H)
_enabled = _api("IsWindowEnabled", w.BOOL, H)
_zoom = _api("IsZoomed", w.BOOL, H)
_iconic = _api("IsIconic", w.BOOL, H)
_hit = _api("WindowFromPoint", H, w.POINT)
_move = _api("SetCursorPos", w.BOOL, ct.c_int, ct.c_int)
_position = _api("GetCursorPos", w.BOOL, ct.POINTER(w.POINT))
_key = _api("GetAsyncKeyState", ct.c_short, ct.c_int)
_send = _api(
    "SendMessageTimeoutW",
    ct.c_ssize_t,
    H,
    w.UINT,
    w.WPARAM,
    w.LPARAM,
    w.UINT,
    w.UINT,
    ct.POINTER(ct.c_size_t),
)
_register = _api("RegisterHotKey", w.BOOL, H, ct.c_int, w.UINT, w.UINT)
_unregister = _api("UnregisterHotKey", w.BOOL, H, ct.c_int)
_peek = _api("PeekMessageW", w.BOOL, ct.POINTER(w.MSG), H, w.UINT, w.UINT, w.UINT)


class EmergencyStop:
    """The hotkey thread never waits for the operator interface or gate lock.

    Ctrl+Alt+F8 and `emergency()` latch the shared stop for every JARVIS process. The
    listener also ends this process's work when another process latches it.
    """

    def __init__(self, flag: Path | None = None):
        self.stopped = Event()
        self.ready = Event()
        self.flag = flag
        self.thread = Thread(target=self._listen, daemon=True)

    def start(self) -> None:
        if emergency.active(self.flag):
            self.stopped.set()
            raise emergency.EmergencyActive
        self.thread.start()
        if not self.ready.wait(2) or self.stopped.is_set():
            self.stopped.set()
            raise Denied

    def emergency(self) -> None:
        emergency.trigger(self.flag)
        self.stopped.set()

    def _listen(self) -> None:
        try:
            if not _register(None, 1, 0x4003, 0x77):  # Ctrl+Alt+F8, MOD_NOREPEAT
                return
            self.ready.set()
            msg = w.MSG()
            ticks = 0
            while not self.stopped.wait(0.01):
                if _peek(ct.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY
                    emergency.trigger(self.flag)
                    return
                ticks += 1
                if ticks % 5 == 0 and emergency.active(self.flag):
                    return
        finally:
            self.stopped.set()
            self.ready.set()
            _unregister(None, 1)

    def close(self) -> None:
        self.stopped.set()
        self.thread.join(1)


def _pid(hwnd: int) -> int:
    pid = w.DWORD()
    if not _owner(hwnd, ct.byref(pid)):
        raise Denied
    return pid.value


def _message(hwnd: int, msg: int, wp: int = 0, lp: int = 0) -> int:
    result = ct.c_size_t()
    # SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
    if not _send(hwnd, msg, wp, lp, 0x22, 150, ct.byref(result)):
        raise Denied
    return result.value


def _point(target: Target) -> tuple[int, int]:
    l, t, r, b = target.bounds
    x, y = (l + r) // 2, (t + b) // 2
    if _hit(w.POINT(x, y)) != target.control or any(_key(k) < 0 for k in (1, 2, 4, 5, 6)):
        raise Denied
    return x, y


class WindowsPad:
    def __init__(self):
        self._child: subprocess.Popen | None = None

    def resolve(self, action: Action) -> Target | None:
        child = self._child
        if child is None or child.poll() is not None:
            if action is Action.LAUNCH:
                return None
            raise Denied
        if action is Action.LAUNCH:
            raise Denied
        window = None
        for _ in range(256):
            window = _find(None, window, "TkTopLevel", None)
            if not window:
                raise Denied
            if _pid(window) == child.pid:
                break
        else:
            raise Denied
        if _iconic(window) or not _visible(window) or not _enabled(window):
            raise Denied
        control = window
        if action not in (Action.MAXIMIZE, Action.RESTORE):
            frame = _find(window, None, "TkChild", None)
            number = 101 if action in (Action.MOVE, Action.CLICK) else 102
            control = _item(frame, number) if frame else None
            if (
                not control
                or _pid(control) != child.pid
                or not _visible(control)
                or not _enabled(control)
            ):
                raise Denied
        rect = w.RECT()
        if not _rect(control, ct.byref(rect)) or child.poll() is not None:
            raise Denied
        bounds = rect.left, rect.top, rect.right, rect.bottom
        target = Target(child.pid, window, control, bounds, bool(_zoom(window)))
        if action is Action.MOVE:
            _point(target)
        return target

    def _launch(self, check: Callable[[], None]) -> None:
        pad = Path(__file__).resolve().with_name("pad.py")
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA"}
        }
        check()
        # A Windows venv redirector owns a different PID from the GUI process.
        python = Path(sys.base_prefix) / "python.exe"
        self._child = subprocess.Popen(
            [python, "-I", "-B", pad],
            cwd=pad.parent,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        until = monotonic() + 4
        while monotonic() < until:
            check()
            if self._child.poll() is not None:
                raise Denied
            try:
                self.resolve(Action.CLICK)
                self.resolve(Action.TYPE)
                return
            except Denied:
                try:
                    self._child.wait(0.05)
                except subprocess.TimeoutExpired:
                    continue
        raise Denied

    def perform(
        self, action: Action, target: Target | None, char: str, check: Callable[[], None]
    ) -> None:
        if action is Action.LAUNCH:
            self._launch(check)
            return
        if target is None or self.resolve(action) != target:
            raise Denied
        hwnd = target.control
        if action is Action.MOVE:
            x, y = _point(target)
            check()
            pos = w.POINT()
            if not _move(x, y) or not _position(ct.byref(pos)) or (pos.x, pos.y) != (x, y):
                raise Denied
            return
        if action in (Action.MAXIMIZE, Action.RESTORE):
            maximize = action is Action.MAXIMIZE
            check()
            _message(hwnd, 0x0112, 0xF030 if maximize else 0xF120)  # WM_SYSCOMMAND
            if bool(_zoom(hwnd)) != maximize:
                raise Denied
            return
        # Read a narrow outcome signal. Never retrieve editor content.
        match action:
            case Action.CLICK:
                query, command, arg, delta = 0xF0, 0xF5, 0, 0  # BM_GETCHECK, BM_CLICK
            case Action.TYPE:
                selection = _message(hwnd, 0xB0)  # EM_GETSEL
                if selection == 0xFFFFFFFF or selection >> 16 != selection & 0xFFFF:
                    raise Denied
                query, command, arg, delta = 0xE, 0x102, ord(char), 0  # WM_GETTEXTLENGTH, WM_CHAR
            case Action.UP | Action.DOWN:
                query, command, arg, delta = 0xCE, 0xB6, 0, 3 if action is Action.DOWN else -3
            case _:
                raise Denied
        before = _message(hwnd, query)
        if self.resolve(action) != target:
            raise Denied
        check()
        _message(hwnd, command, arg, delta)
        check()
        if self.resolve(action) != target:
            raise Denied
        try:
            after = _message(hwnd, query)
        except Denied:
            # Only the read may be repeated. Never resend a character, click or scroll.
            check()
            if self.resolve(action) != target:
                raise Denied from None
            logging.getLogger("jarvis").info("control_verification_retry")
            check()
            after = _message(hwnd, query)
        expected = 1 - before if action is Action.CLICK else before + (delta or 1)
        if after != expected:
            raise Denied
