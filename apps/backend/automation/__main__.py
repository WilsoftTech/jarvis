"""Operator commands for background automation. Adding or re-allowing a job needs approval."""

import argparse
import sys
from datetime import datetime
from pathlib import Path
from threading import Event

from .. import emergency
from ..control.gate import Denied
from ..core.logging import configure_logging
from ..tools.__main__ import terminal_approval
from ..tools.policy import Declined, Operation, OutOfScope, ToolGate, Unsupported
from . import DEFAULT_DATABASE, DEFAULT_LOCK
from .actions import (
    Action,
    fingerprint,
    grant_digest,
    validate_action,
    validate_file_trigger,
    validate_name,
)
from .notify import ConsoleNotifier, ToastNotifier
from .runner import AlreadyRunning, Runner
from .schedule import Trigger, local, validate
from .store import AutomationUnavailable, Job, JobStore

TICK_SECONDS = 15


def _when(stamp: int | None) -> str:
    return "-" if stamp is None else local(stamp, None).strftime("%Y-%m-%d %H:%M")


def describe_trigger(trigger: Trigger, arguments: dict) -> str:
    if trigger is Trigger.ONCE:
        return f"once at {_when(arguments['at'])}"
    if trigger is Trigger.INTERVAL:
        return f"every {arguments['minutes']} minutes"
    if trigger is Trigger.DAILY:
        return f"daily at {arguments['time']}"
    return f"when {arguments['path']} changes in {arguments['workspace']}"


def describe_action(action: Action, arguments: dict) -> str:
    if action is Action.NOTIFY:
        return f"show reminder {arguments['message']!r}"
    return f"count matches for {arguments['query']!r} in {arguments['workspace']} (read only)"


def describe(job: Job) -> str:
    grant = "allowed" if job.permitted else "permission revoked"
    return (
        f"#{job.id} [{job.state.value}, {grant}] {job.name}\n"
        f"    {describe_action(job.action, job.arguments)}, "
        f"{describe_trigger(job.trigger, job.trigger_arguments)} | next {_when(job.next_due)}"
    )


def _review_text(name: str, action: Action, arguments: dict, trigger: Trigger, targs: dict):
    summary = f"{name}: {describe_action(action, arguments)}"
    preview = (
        f"When: {describe_trigger(trigger, targs)}\n"
        "Runs only while `run` is active. Pause, quiet hours, cancel and revoke stop it.\n"
        "It reads only what is listed and shows a notification. It never changes files."
    )
    return summary, preview


def _at(text: str) -> int:
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return int(datetime.strptime(text, pattern).astimezone().timestamp())
        except ValueError:
            continue
    raise Unsupported("Use a local time such as 2026-12-31 09:00")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python -m apps.backend.automation",
        description="Schedule opt-in reminders and read-only checks that run while you allow it.",
    )
    root.add_argument("--database", type=Path, default=DEFAULT_DATABASE, help=argparse.SUPPRESS)
    root.add_argument("--lock", type=Path, default=DEFAULT_LOCK, help=argparse.SUPPRESS)
    root.add_argument("--emergency", type=Path, help=argparse.SUPPRESS)
    commands = root.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="Schedule a job after you approve it")
    add.add_argument("name")
    what = add.add_mutually_exclusive_group(required=True)
    what.add_argument("--notify", metavar="MESSAGE", help="Show this reminder")
    what.add_argument("--search", metavar="TEXT", help="Count matches in --workspace files")
    when = add.add_mutually_exclusive_group(required=True)
    when.add_argument("--at", metavar="'YYYY-MM-DD HH:MM'", help="Once, at this local time")
    when.add_argument("--every", type=int, metavar="MINUTES", help="Repeat at this interval")
    when.add_argument("--daily", metavar="HH:MM", help="Every day at this local time")
    when.add_argument("--on-change", metavar="PATH", help="When this workspace file changes")
    add.add_argument("--workspace", type=Path, help="The folder a search or file trigger uses")

    show = commands.add_parser("list", help="Show scheduled jobs")
    show.add_argument("--all", action="store_true", help="Include cancelled and finished jobs")
    history = commands.add_parser("history", help="Show recent runs")
    history.add_argument("job", nargs="?", type=int)
    history.add_argument("-n", type=int, default=20)
    for name, help_text in (
        ("pause", "Pause one job, or everything when no job is given"),
        ("resume", "Resume one job, or everything when no job is given"),
    ):
        commands.add_parser(name, help=help_text).add_argument("job", nargs="?", type=int)
    for name, help_text in (
        ("cancel", "Cancel a job for good"),
        ("revoke", "Withdraw a job's permission. It is recorded as denied when due"),
        ("grant", "Allow a revoked job again after review"),
    ):
        commands.add_parser(name, help=help_text).add_argument("job", type=int)
    quiet = commands.add_parser("quiet", help="Set quiet hours, such as 22:00 07:00, or off")
    quiet.add_argument("window", nargs="+", metavar="TIME")
    commands.add_parser("status", help="Show pause, quiet hours and job counts")
    run = commands.add_parser("run", help="Run due jobs in this terminal until stopped")
    run.add_argument("--once", action="store_true", help="Run due jobs once and exit")
    run.add_argument("--notifier", choices=("toast", "console"), default="toast")
    run.add_argument("--tick", type=float, default=TICK_SECONDS, help=argparse.SUPPRESS)
    commands.add_parser("stop", help="Ask the running instance to exit")
    return root


def _add(store: JobStore, options: argparse.Namespace, gate: ToolGate, approve) -> Job:
    name = validate_name(options.name)
    workspace = str(options.workspace) if options.workspace is not None else None
    if options.notify is not None:
        action, arguments = validate_action(Action.NOTIFY, {"message": options.notify})
    else:
        action, arguments = validate_action(
            Action.SEARCH_COUNT, {"workspace": workspace, "query": options.search}
        )
    now = store.clock()
    fingerprint_value = None
    if options.on_change is not None:
        trigger = Trigger.FILE
        targs = validate_file_trigger({"workspace": workspace, "path": options.on_change})
        fingerprint_value = fingerprint(targs)
    elif options.at is not None:
        trigger, targs = validate(Trigger.ONCE, {"at": _at(options.at)}, now)
    elif options.every is not None:
        trigger, targs = validate(Trigger.INTERVAL, {"minutes": options.every}, now)
    else:
        trigger, targs = validate(Trigger.DAILY, {"time": options.daily}, now)
    summary, preview = _review_text(name, action, arguments, trigger, targs)
    return gate.authorize(
        Operation.SCHEDULE,
        lambda: {"grant": grant_digest(name, action, arguments, trigger, targs)},
        summary,
        preview,
        approve,
        lambda: store.add(name, action, arguments, trigger, targs, fingerprint=fingerprint_value),
    )


def _grant(store: JobStore, job_id: int, gate: ToolGate, approve) -> None:
    job = store.get(job_id)
    if job is None or job.state.value not in ("active", "paused"):
        raise Unsupported("No open job has that number")
    if job.permitted:
        print("That job is already allowed.")
        return
    summary, preview = _review_text(
        job.name, job.action, job.arguments, job.trigger, job.trigger_arguments
    )

    def binding() -> dict:
        current = store.get(job_id)
        if current != job:
            raise Denied
        return {"job": job.id, "state": job.state.value}

    if not gate.authorize(
        Operation.SCHEDULE, binding, summary, preview, approve, lambda: store.regrant(job)
    ):
        raise Denied
    print(f"Job #{job_id} is allowed again.")


def _toggle(store: JobStore, options: argparse.Namespace) -> None:
    pause = options.command == "pause"
    if options.job is None:
        store.set_paused(pause)
        print("All jobs paused." if pause else "Jobs resumed. A missed occurrence runs once.")
        return
    changed = store.pause(options.job) if pause else store.resume(options.job)
    if not changed:
        raise Unsupported("No job with that number can be " + ("paused" if pause else "resumed"))
    print(f"Job #{options.job} {'paused' if pause else 'resumed'}.")


def run(arguments: list[str] | None = None, approve=terminal_approval, notifier=None) -> int:
    options = parser().parse_args(arguments)
    configure_logging("WARNING")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    gate = ToolGate()
    store = None
    try:
        store = JobStore(options.database)
        command = options.command
        if command == "add":
            job = _add(store, options, gate, approve)
            print(f"Scheduled.\n{describe(job)}")
        elif command == "list":
            jobs = store.jobs(include_closed=options.all)
            for job in jobs:
                print(describe(job))
            if not jobs:
                print("No jobs are scheduled.")
        elif command == "history":
            for entry in store.runs(options.job, options.n):
                print(
                    f"job #{entry.job_id}  due {_when(entry.due)}  "
                    f"{entry.outcome.value:<11} at {_when(entry.finished or entry.claimed)}"
                )
        elif command in ("pause", "resume"):
            _toggle(store, options)
        elif command == "cancel":
            if not store.cancel(options.job):
                raise Unsupported("No open job has that number")
            print(f"Job #{options.job} cancelled.")
        elif command == "revoke":
            if not store.revoke(options.job):
                raise Unsupported("No allowed open job has that number")
            print(f"Permission withdrawn for job #{options.job}.")
        elif command == "grant":
            _grant(store, options.job, gate, approve)
        elif command == "quiet":
            if options.window == ["off"]:
                store.set_quiet(None)
                print("Quiet hours off.")
            elif len(options.window) == 2:
                store.set_quiet((options.window[0], options.window[1]))
                print(f"Quiet hours {options.window[0]} to {options.window[1]}. Jobs wait.")
            else:
                raise Unsupported("Use quiet START END, such as quiet 22:00 07:00, or quiet off")
        elif command == "status":
            controls = store.controls()
            jobs = store.jobs()
            window = "off" if controls.quiet is None else " to ".join(controls.quiet)
            print(
                f"{'Paused' if controls.paused else 'Not paused'} | quiet hours {window} | "
                f"{sum(job.state.value == 'active' for job in jobs)} active, "
                f"{sum(job.state.value == 'paused' for job in jobs)} paused"
            )
        elif command == "stop":
            store.request_stop()
            print("Stop requested. The runner exits within a second.")
        elif command == "run":
            if options.tick < 0.2:
                raise Unsupported("The tick must be at least 0.2 seconds")
            chosen = notifier or (
                ConsoleNotifier() if options.notifier == "console" else ToastNotifier()
            )
            runner = Runner(store, chosen, stop=Event(), flag=options.emergency)
            if not options.once:
                print("Running due jobs. Press Ctrl+C or run `stop` to exit.", flush=True)
            try:
                runner.serve(options.tick, options.lock, once=options.once)
            except KeyboardInterrupt:
                runner.stop.set()
            if emergency.active(options.emergency):
                raise emergency.EmergencyActive
            print("Stopped.", flush=True)
    except Declined:
        print("Declined. Nothing changed.", file=sys.stderr)
        return 4
    except OutOfScope as exc:
        print(f"Denied: {exc}" if str(exc) else "Denied.", file=sys.stderr)
        return 3
    except Denied:
        print("The review expired or the job changed. Nothing changed.", file=sys.stderr)
        return 4
    except Unsupported as exc:
        print(exc, file=sys.stderr)
        return 2
    except emergency.EmergencyActive:
        print(emergency.MESSAGE, file=sys.stderr)
        return emergency.EXIT_STOPPED
    except AlreadyRunning:
        print("Another runner is already active.", file=sys.stderr)
        return 5
    except AutomationUnavailable:
        print("The automation store could not be used.", file=sys.stderr)
        return 1
    except OSError:
        print("The file operation failed.", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
