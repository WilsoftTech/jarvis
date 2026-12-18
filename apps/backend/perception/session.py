"""Single-use approval state and bounded, cancellable Windows worker."""

import json
import os
import subprocess
import threading
import time
from pathlib import Path

from .visual import guide_steps

SELECT_SECONDS = 5
APPROVAL_SECONDS = 30
WORKER_SECONDS = 10


def monitors(rect: dict, displays: list[dict]) -> list[int]:
    """Return all intersecting displays in virtual-desktop coordinates."""
    return [
        index
        for index, screen in enumerate(displays, start=1)
        if all(
            rect[axis] < screen[axis] + screen[length] and screen[axis] < rect[axis] + rect[length]
            for axis, length in (("x", "width"), ("y", "height"))
        )
    ]


class Worker:
    def __init__(self, request: dict):
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        script = Path(__file__).with_name("windows.ps1")
        self.process = subprocess.Popen(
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
        self.result = None
        self.thread = threading.Thread(target=self._read, args=(request,), daemon=True)
        self.thread.start()

    def _read(self, request: dict) -> None:
        try:
            output, _ = self.process.communicate(json.dumps(request).encode("ascii") + b"\n")
            if self.process.returncode == 0:
                self.result = json.loads(output)
        except (ValueError, OSError):
            self.result = None

    def cancel(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.thread.join(timeout=1)
        self.result = None


class Session:
    """Only a fresh local selection can authorize one read. No saved permissions."""

    def __init__(self, worker=Worker, clock=time.monotonic):
        self.worker = worker
        self.clock = clock
        self._reset()

    def _reset(self) -> None:
        self.selection = None
        self.expires = 0
        self.pending = None
        self.running = None
        self.guide_target = None
        self.showing = False

    def revoke(self) -> None:
        worker = self.running
        self._reset()
        if worker is not None:
            worker.cancel()

    def schedule(self, action: str) -> None:
        if self.pending or self.running:
            raise RuntimeError("Operation in progress")
        request = {"action": action, "picker": os.getpid()}
        if action in ("controls", "preview", "visual", "guide"):
            if not self.selection or self.clock() >= self.expires:
                self.revoke()
                raise PermissionError("Select the window again")
            request["target"] = self.selection
            if action == "guide":
                self.guide_target = self.selection.copy()
                request.update(action="visual", guide=True)
        elif action not in ("displays", "select"):
            raise ValueError("Unsupported operation")
        self.selection = None
        self.pending = request
        self.due = self.clock() + (0 if action == "displays" else SELECT_SECONDS)

    def poll(self):
        now = self.clock()
        if self.pending and now >= self.due:
            request, self.pending = self.pending, None
            if now > self.due + 2 or ("target" in request and now >= self.expires):
                raise TimeoutError
            self.running = self.worker(request)
            self.deadline = now + WORKER_SECONDS
            if "target" in request:
                self.deadline = min(self.deadline, self.expires)
        if self.running:
            if now >= self.deadline:
                self.revoke()
                raise TimeoutError
            if not self.running.thread.is_alive():
                result = self.running.result
                self.running = None
                target, self.guide_target = self.guide_target, None
                self.showing = False
                if not result or "error" in result:
                    raise RuntimeError("Window unavailable")
                if target is not None:
                    steps = guide_steps(result["visual"], result["edges"])
                    if not steps:
                        return {"ended": False}
                    self.running = self.worker(
                        {
                            "action": "overlay",
                            "target": target,
                            "steps": steps,
                            "picker": os.getpid(),
                        }
                    )
                    self.showing = True
                    self.deadline = now + WORKER_SECONDS + 30
                    return None
                if "target" in result:
                    if not monitors(result["target"], result["displays"]):
                        raise RuntimeError("Window outside displays")
                    self.selection = result["target"].copy()
                    self.expires = now + APPROVAL_SECONDS
                return result
        return None
