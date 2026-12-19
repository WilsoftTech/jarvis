"""The native host of one task: a PowerShell child speaking JSON lines over private pipes."""

import json
import os
import subprocess
import threading
from pathlib import Path
from queue import Empty, Queue

from ..control.gate import Denied

START_SECONDS = 15
REQUEST_SECONDS = 6


class Host:
    """One request at a time. A late or malformed answer, or a timeout, ends the host."""

    def __init__(self) -> None:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        script = Path(__file__).with_name("hands.ps1")
        self._child = subprocess.Popen(
            [
                str(shell),
                "-NoProfile",
                "-NonInteractive",
                "-MTA",
                "-ExecutionPolicy",
                "RemoteSigned",
                "-File",
                str(script),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={k: v for k, v in os.environ.items() if k.upper() != "JARVIS_API_TOKEN"},
        )
        self._lines: Queue[bytes] = Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        if self._next(START_SECONDS) != {"ready": True}:
            self.close()
            raise Denied

    def _read(self) -> None:
        for line in iter(lambda: self._child.stdout.readline(1 << 20), b""):
            self._lines.put(line)
        self._lines.put(b"")

    def _next(self, seconds: float) -> dict:
        try:
            line = self._lines.get(timeout=seconds)
            value = json.loads(line)
        except (Empty, ValueError):
            self.close()
            raise Denied from None
        if type(value) is not dict:
            self.close()
            raise Denied
        return value

    def call(self, op: str, seconds: float = REQUEST_SECONDS, **arguments) -> dict:
        with self._lock:
            if self._child.poll() is not None:
                raise Denied
            try:
                self._child.stdin.write(json.dumps({"op": op, **arguments}).encode() + b"\n")
                self._child.stdin.flush()
            except OSError:
                self.close()
                raise Denied from None
            answer = self._next(seconds)
            if "error" in answer:
                raise Denied
            return answer

    def close(self) -> None:
        if self._child.poll() is None:
            try:
                self._child.kill()
            except OSError:
                pass
        try:
            self._child.wait(2)
        except subprocess.TimeoutExpired:
            pass
