"""Notification delivery. Notices are shown to the operator and never logged."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Protocol

from .actions import Notice

TOAST_SECONDS = 15


class NotifyError(Exception):
    """The notice could not be shown."""


class Notifier(Protocol):
    def show(self, notice: Notice) -> None: ...


class ConsoleNotifier:
    """Prints notices in the runner's terminal."""

    def __init__(self, stream=None) -> None:
        self.stream = stream

    def show(self, notice: Notice) -> None:
        stream = self.stream or sys.stdout
        print(f"Notice · {notice.title}: {notice.text}", file=stream, flush=True)


class ToastNotifier:
    """Windows toast through a short-lived PowerShell child that reads the notice on stdin."""

    def show(self, notice: Notice) -> None:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        script = Path(__file__).with_name("toast.ps1")
        request = json.dumps({"title": notice.title, "text": notice.text}, ensure_ascii=True)
        try:
            completed = subprocess.run(
                [
                    str(shell),
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "RemoteSigned",
                    "-File",
                    str(script),
                ],
                check=False,
                input=request + "\n",
                capture_output=True,
                text=True,
                encoding="ascii",
                errors="replace",
                timeout=TOAST_SECONDS,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")},
            )
        except (OSError, subprocess.TimeoutExpired, KeyError):
            raise NotifyError from None
        if completed.returncode or completed.stdout.strip() != '{"shown":true}':
            raise NotifyError
