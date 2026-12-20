"""Require real native window launch and close on a private, noninteractive desktop.

Run with the staged interpreter. Never change the visible desktop or use existing windows.
"""

import ctypes
import os
import runpy
import subprocess
import sys
import tempfile
import uuid
from ctypes import wintypes as w
from pathlib import Path


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", w.DWORD),
        ("reserved", w.LPWSTR),
        ("desktop", w.LPWSTR),
        ("title", w.LPWSTR),
        ("position_size_flags", w.DWORD * 7),
        ("show", w.WORD),
        ("reserved_size", w.WORD),
        ("reserved_data", w.LPVOID),
        ("handles", w.HANDLE * 3),
    ]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def child(name: str) -> None:
    user = ctypes.WinDLL("user32")
    user.GetThreadDesktop.restype = w.HANDLE
    desktop = user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
    actual = ctypes.create_unicode_buffer(128)
    if (
        not user.GetUserObjectInformationW(
            w.HANDLE(desktop), 2, actual, ctypes.sizeof(actual), None
        )
        or actual.value != name
        or not name.startswith("JarvisProbe-")
    ):
        raise SystemExit("Private desktop required")
    with tempfile.TemporaryDirectory() as folder:
        os.environ["LOCALAPPDATA"] = folder
        probe = runpy.run_path(str(Path(__file__).with_name("release_probe.py")))
        probe["control"]()


def exercise(name: str) -> None:
    setup = StartupInfo(ctypes.sizeof(StartupInfo), None, name)
    info = ProcessInfo()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    command = ctypes.create_unicode_buffer(
        subprocess.list2cmdline([sys.executable, "-B", str(Path(__file__).resolve()), name])
    )
    if not kernel.CreateProcessW(
        sys.executable,
        command,
        None,
        None,
        False,
        subprocess.CREATE_NO_WINDOW,
        None,
        None,
        ctypes.byref(setup),
        ctypes.byref(info),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    process = w.HANDLE(info.process)
    try:
        if kernel.WaitForSingleObject(process, 120000) != 0:
            kernel.TerminateProcess(process, 1)
            raise SystemExit("Private desktop test timed out")
        code = w.DWORD()
        if not kernel.GetExitCodeProcess(process, ctypes.byref(code)) or code.value:
            raise SystemExit("Private desktop test failed")
    finally:
        kernel.CloseHandle(w.HANDLE(info.thread))
        kernel.CloseHandle(process)


def main() -> None:
    for key in list(os.environ):
        if key.upper().startswith("JARVIS"):
            del os.environ[key]
    if len(sys.argv) == 2:
        child(sys.argv[1])
        return
    from apps.backend import release

    if not release.verify(Path(sys.executable).parents[1]).ok:
        raise SystemExit("Staged files do not match the manifest")
    name = "JarvisProbe-" + uuid.uuid4().hex
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.restype = w.HANDLE
    desktop = user.CreateDesktopW(name, None, None, 0, 0x01FF, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        exercise(name)
        print("PASS  Standard-user release worker opened and closed its own signed dialog")
    finally:
        user.CloseDesktop(w.HANDLE(desktop))


if __name__ == "__main__":
    main()
