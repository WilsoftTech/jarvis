"""Phase 13 acceptance: real runner processes, a restart, and every control that stops a job.

Jobs are added through the CLI with a scripted approver. Runners are separate processes
printing notices to their console, so each check reads what a process actually showed.
Everything lives in a temporary folder that is removed at the end.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from apps.backend.automation import __main__ as cli
from apps.backend.automation.store import JobStore, Outcome

ROOT = Path(__file__).resolve().parents[1]
TICK = "0.5"


class Check:
    def __init__(self) -> None:
        self.failures = 0

    def __call__(self, condition: bool, label: str) -> None:
        print(f"{'PASS' if condition else 'FAIL'}  {label}", flush=True)
        self.failures += not condition


def local_time(seconds: float) -> str:
    return (datetime.now() + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")


class Lab:
    def __init__(self, folder: Path) -> None:
        self.database = folder / "automation.sqlite3"
        self.lock = folder / "automation.lock"

    def args(self, *more: str) -> list[str]:
        return ["--database", str(self.database), "--lock", str(self.lock), *more]

    def cli(self, *more: str, approve=lambda review: True) -> int:
        return cli.run(self.args(*more), approve=approve)

    def add_once(self, name: str, seconds: float) -> int:
        assert (
            self.cli("add", name, "--notify", f"{name} reminder", "--at", local_time(seconds)) == 0
        )
        with self.store() as store:
            return max(job.id for job in store.jobs(include_closed=True))

    def store(self) -> JobStore:
        return JobStore(self.database)

    def start(self, notifier: str = "console") -> subprocess.Popen:
        return subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "apps.backend.automation",
                *self.args("run", "--notifier", notifier, "--tick", TICK),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def stop(self, process: subprocess.Popen) -> tuple[str, int]:
        assert self.cli("stop") == 0
        out, _ = process.communicate(timeout=15)
        return out, process.returncode

    def outcomes(self, job: int) -> list[Outcome]:
        with self.store() as store:
            return [run.outcome for run in store.runs(job)]


def main() -> int:
    options = argparse.ArgumentParser()
    options.add_argument("--toast", action="store_true", help="Also show one real Windows toast")
    options.add_argument("--base", type=Path, help="Folder for the temporary lab")
    toast = options.parse_args()
    check = Check()
    folder = Path(tempfile.mkdtemp(prefix="jarvis-automation-", dir=toast.base))
    try:
        lab = Lab(folder)

        # 1. A once job survives a runner restart before it is due and runs exactly once.
        job = lab.add_once("Restart", 6)
        first = lab.start()
        time.sleep(2)
        first.kill()
        first.communicate(timeout=15)
        check(lab.outcomes(job) == [], "Runner killed before the due time ran nothing")
        second = lab.start()
        time.sleep(1.5)
        check(lab.cli("run", "--once") == 5, "A second runner is refused while one is active")
        time.sleep(5)
        out, code = lab.stop(second)
        check(code == 0 and out.count("Restart reminder") == 1, "Restarted runner showed it once")
        third = lab.start()
        time.sleep(2.5)
        out, _ = lab.stop(third)
        check("Restart reminder" not in out, "A later restart did not repeat it")
        check(lab.outcomes(job) == [Outcome.DONE], "History has one completed run")

        # 2. A claim cut short by a crash is marked interrupted and never dispatched.
        job = lab.add_once("Crash", 1)
        time.sleep(1.5)
        with lab.store() as store:
            current = store.get(job)
            store.claim(current, current.next_due, None, True)
        runner = lab.start()
        time.sleep(1.5)
        out, _ = lab.stop(runner)
        check(
            "Crash reminder" not in out and lab.outcomes(job) == [Outcome.INTERRUPTED],
            "An interrupted claim was recorded and not repeated",
        )

        # 3. Pause, cancel and revoke while due, then resume.
        paused = lab.add_once("Paused", 3)
        cancelled = lab.add_once("Cancelled", 3)
        revoked = lab.add_once("Revoked", 3)
        held = lab.add_once("Held", 3)
        regranted = lab.add_once("Regranted", 3)
        check(
            lab.cli("revoke", str(regranted)) == 0 and lab.cli("grant", str(regranted)) == 0,
            "Revoked and allowed another job again after review",
        )
        check(lab.cli("pause", str(paused)) == 0, "Paused one job")
        check(lab.cli("cancel", str(cancelled)) == 0, "Cancelled one job")
        check(lab.cli("revoke", str(revoked)) == 0, "Revoked one job's permission")
        check(lab.cli("pause") == 0, "Paused everything")
        runner = lab.start()
        time.sleep(5)
        check(lab.outcomes(held) == [], "Global pause held a due job")
        check(lab.cli("resume") == 0, "Resumed everything")
        time.sleep(2)
        out, _ = lab.stop(runner)
        check(out.count("Held reminder") == 1, "The held job ran once after resume")
        check("Paused reminder" not in out and lab.outcomes(paused) == [], "Paused job did not run")
        check(
            "Cancelled reminder" not in out and lab.outcomes(cancelled) == [],
            "Cancelled job did not run",
        )
        check(
            "Revoked reminder" not in out and lab.outcomes(revoked) == [Outcome.DENIED],
            "Revoked job was denied",
        )
        check(out.count("Regranted reminder") == 1, "The job allowed again ran once")
        check(lab.cli("grant", str(revoked)) == 2, "A denied once job cannot be allowed again")

        # 4. Quiet hours defer a due job until they are turned off.
        now = datetime.now()
        start = (now - timedelta(minutes=1)).strftime("%H:%M")
        end = (now + timedelta(minutes=3)).strftime("%H:%M")
        check(lab.cli("quiet", start, end) == 0, f"Quiet hours {start} to {end}")
        quiet = lab.add_once("Quiet", 2)
        runner = lab.start()
        time.sleep(4)
        check(lab.outcomes(quiet) == [], "Quiet hours deferred the due job")
        check(lab.cli("quiet", "off") == 0, "Quiet hours off")
        time.sleep(2)
        out, _ = lab.stop(runner)
        check(out.count("Quiet reminder") == 1, "The deferred job ran once afterwards")
        check(lab.cli("resume", str(paused)) == 0, "Resumed the paused job")
        runner = lab.start()
        time.sleep(1.5)
        out, _ = lab.stop(runner)
        check(out.count("Paused reminder") == 1, "The resumed job ran once")

        # 5. Optional real toast through the Windows notifier.
        if toast.toast:
            shown = lab.add_once("Toast", 1)
            time.sleep(1.5)
            code = cli.run(lab.args("run", "--once", "--notifier", "toast"))
            check(code == 0 and lab.outcomes(shown) == [Outcome.DONE], "A Windows toast was shown")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    check(not folder.exists(), "No temporary files remain")
    print("All checks passed." if not check.failures else f"{check.failures} checks failed.")
    return 1 if check.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
