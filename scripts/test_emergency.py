"""Phase 14 acceptance: one shared emergency stop across real JARVIS processes.

Uses a temporary stop flag, never the checkout's data/emergency.stop. Each process runs the
real entry point. Panels get the temporary flag through a small runpy wrapper. While the stop
is latched no entry point may start work; while processes run, latching it must stop them all.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from apps.backend import emergency

ROOT = Path(__file__).resolve().parents[1]
BUDGET_MS = 250
LISTENER = (
    "import sys; from pathlib import Path\n"
    "from apps.backend.control.windows import EmergencyStop\n"
    "s = EmergencyStop(Path(sys.argv[1])); s.start(); print('ready', flush=True)\n"
    "s.stopped.wait()"
)
WRAPPER = (
    "import runpy, sys\nfrom pathlib import Path\nfrom apps.backend import emergency\n"
    "emergency.DEFAULT_FLAG = Path(sys.argv[1])\nsys.argv = [sys.argv[2], *sys.argv[3:]]\n"
    "runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)"
)


class Check:
    failures = 0

    def __call__(self, condition: bool, label: str) -> None:
        print(f"{'PASS' if condition else 'FAIL'}  {label}", flush=True)
        self.failures += not condition


def module(flag: Path, name: str, *arguments: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-c", WRAPPER, str(flag), name, *arguments],
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )


def stop_cli(flag: Path, *arguments: str, stdin: str = "") -> subprocess.CompletedProcess:
    """The emergency CLI with an explicit flag. Running it through runpy would reset the path."""
    code = (
        "import sys\nfrom pathlib import Path\nfrom apps.backend import emergency\n"
        "raise SystemExit(emergency.main(sys.argv[2:], Path(sys.argv[1])))"
    )
    return subprocess.run(
        [sys.executable, "-B", "-c", code, str(flag), *arguments],
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def start(flag: Path, name: str, *arguments: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-B", "-c", WRAPPER, str(flag), name, *arguments],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def ready(process: subprocess.Popen, marker: str, seconds: float = 20) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = process.stdout.readline()
        if marker in line:
            return True
        if not line and process.poll() is not None:
            return False
    return False


def main() -> int:
    options = argparse.ArgumentParser()
    options.add_argument("--base", type=Path, help="Folder for temporary files")
    folder = Path(tempfile.mkdtemp(prefix="jarvis-emergency-", dir=options.parse_args().base))
    flag = folder / "emergency.stop"
    check = Check()
    try:
        workspace = folder / "work"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("synthetic", encoding="utf-8")
        automation = ["--database", str(folder / "a.sqlite3"), "--lock", str(folder / "a.lock")]

        # 1. While latched, no entry point starts work.
        stopped = emergency.main(["stop"], flag)
        check(stopped == 0 and emergency.active(flag), "The stop command latched the shared stop")
        for name in ("apps.backend.control", "apps.backend.agent", "apps.backend.browser"):
            result = module(flag, name)
            check(
                result.returncode != 0 and "emergency stop is latched" in result.stderr,
                f"{name} refused to open while stopped",
            )
        result = module(flag, "apps.backend.tools", "--workspace", str(workspace), "ls")
        check(result.returncode == emergency.EXIT_STOPPED, "Tools CLI refused while stopped")
        result = module(flag, "apps.backend.automation", *automation, "run", "--once")
        check(result.returncode == emergency.EXIT_STOPPED, "Automation runner refused")
        result = module(
            flag, "apps.backend.memory", "--database", str(folder / "m.sqlite3"),
            "--no-semantic", "remember", "Synthetic preference",
        )  # fmt: skip
        check(result.returncode == emergency.EXIT_STOPPED, "Memory refused a new record")
        result = module(flag, "apps.backend.chat", stdin="hello\n")
        check("emergency stop is latched" in result.stdout, "Chat refused to send a question")
        result = stop_cli(flag, "clear", stdin="CLEAR\n")
        check(
            result.returncode == emergency.EXIT_STOPPED and emergency.active(flag),
            "Clearing without an interactive terminal was refused",
        )

        # 2. Running processes all stop when another process latches it.
        emergency.clear(flag)
        runner = start(flag, "apps.backend.automation", *automation, "run", "--notifier",
                       "console")  # fmt: skip
        listener = subprocess.Popen(
            [
                sys.executable, "-B", "-c", LISTENER, str(flag),
            ],
            cwd=ROOT, stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        check(ready(runner, "Running due jobs"), "Automation runner started")
        check(ready(listener, "ready", 5), "Hotkey listener started")
        time.sleep(0.5)
        begin = time.perf_counter()
        emergency.main(["stop"], flag)
        quiet = {}
        while len(quiet) < 2 and time.perf_counter() - begin < 10:
            for label, process in (("runner", runner), ("listener", listener)):
                if label not in quiet and process.poll() is not None:
                    quiet[label] = (time.perf_counter() - begin) * 1000
            time.sleep(0.002)
        for process in (runner, listener):
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=10)
        for label in ("runner", "listener"):
            value = quiet.get(label)
            shown = f"{value:.0f} ms" if value is not None else "did not stop"
            check(
                value is not None and value <= BUDGET_MS,
                f"{label.capitalize()} stopped in {shown} (budget {BUDGET_MS} ms)",
            )
        check(runner.returncode == emergency.EXIT_STOPPED, "Runner reported the emergency stop")
        result = stop_cli(flag, "status")
        check(result.returncode == emergency.EXIT_STOPPED, "The stop stayed latched afterwards")
        emergency.clear(flag)
        check(not emergency.active(flag), "The operator cleared the stop")
        result = module(flag, "apps.backend.tools", "--workspace", str(workspace), "ls")
        check(result.returncode == 0, "Work resumes only after clearing")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    check(not folder.exists(), "No temporary files remain")
    print("All checks passed." if not check.failures else f"{check.failures} checks failed.")
    return 1 if check.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
