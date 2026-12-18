"""Local operator interface for a single practice task."""

import argparse
import logging
import sys
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic

from .. import emergency
from ..control.gate import Denied, Review
from ..core.logging import configure_logging
from .task import Goal, Outcome, Result, Task, history_text, plan


def describe(goal: Goal) -> str:
    return "\n".join(f"{i}. {step.value}" for i, step in enumerate(plan(goal), 1))


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare one disposable practice note.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the full sample plan and exit"
    )
    if parser.parse_args().dry_run:
        print(describe(Goal("Practice", inspect_scroll=True)))
        return
    if sys.platform != "win32":
        raise SystemExit("Interactive tasks require Windows.")
    import ctypes
    import tkinter as tk
    from tkinter import ttk

    from ..control.windows import EmergencyStop, WindowsPad
    from ..realtime.coordinator import Coordinator

    configure_logging("INFO")
    ctypes.windll.user32.SetProcessDPIAware()
    stop = EmergencyStop()
    try:
        stop.start()
    except emergency.EmergencyActive:
        raise SystemExit(emergency.MESSAGE) from None
    except Denied:
        raise SystemExit("Cannot register Ctrl+Alt+F8. Agent disabled.") from None
    coordinator = None
    interrupted = Event()
    generation = [0]
    current_goal: list[Goal] = []
    try:
        coordinator = Coordinator()
        root = tk.Tk()
        root.title("JARVIS | Supervised agent")
        root.geometry("+455+60")
        panel = ttk.Frame(root, padding=18)
        panel.pack()
        ttk.Label(panel, text="Prepare a practice note", font=("Segoe UI", 15)).pack(anchor="w")
        ttk.Label(panel, text="Disposable pad only · printable ASCII · no secrets").pack(anchor="w")
        note = ttk.Entry(panel, width=46)
        note.insert(0, "Practice")
        note.pack(fill="x", pady=6)
        toggle = tk.BooleanVar(value=True)
        scroll = tk.BooleanVar(value=False)
        checkbox = ttk.Checkbutton(panel, text="Toggle the checkbox", variable=toggle)
        checkbox.pack(anchor="w")
        browse = ttk.Checkbutton(panel, text="Scroll down and back up", variable=scroll)
        browse.pack(anchor="w")
        keep = tk.BooleanVar(value=False)
        history = ttk.Checkbutton(
            panel, text="Remember the outcome in local task history", variable=keep
        )
        history.pack(anchor="w")
        status = tk.StringVar(value="Preview the plan or start a 90-second task.")
        ttk.Label(panel, textvariable=status, wraplength=380, justify="left").pack(
            anchor="w", pady=10
        )
        messages = SimpleQueue()

        def confirm(review: Review, index: int, expires: float) -> bool:
            accepted = Event()
            messages.put((review, index, expires, accepted))
            while monotonic() < expires and not stop.stopped.is_set() and not interrupted.is_set():
                if accepted.wait(0.05):
                    return True
            return False

        def remember(result: Result) -> str:
            # Opt-in per task. Saves the outcome and step names, never the note text.
            if not keep.get() or not current_goal:
                return ""
            from ..memory import DEFAULT_DATABASE
            from ..memory.store import MemoryStore, MemoryUnavailable, Origin, Scope

            try:
                record = MemoryStore(DEFAULT_DATABASE).remember(
                    Scope.TASK_HISTORY,
                    history_text(current_goal[0], result),
                    origin=Origin.AGENT_TASK,
                )
            except (MemoryUnavailable, ValueError):
                return " Task history was not saved."
            return f" Saved to task history as #{record.id}."

        def work(goal: Goal) -> None:
            try:
                task = Task(WindowsPad(), stop.stopped, coordinator=coordinator)
                messages.put(task.run(goal, confirm))
            except Exception:  # noqa: BLE001 - suppress private exception details at UI boundary
                logging.getLogger("jarvis").error("task_failed")
                stop.stopped.set()

        def start(preview: bool) -> None:
            goal = Goal(note.get(), toggle.get(), scroll.get())
            try:
                summary = describe(goal)
            except ValueError as exc:
                status.set(str(exc))
                return
            if preview:
                status.set("Dry run · no actions\n" + summary)
                return
            note.delete(0, "end")
            current_goal[:] = [goal]
            for widget in (note, checkbox, browse, history, dry, run):
                widget.configure(state="disabled")
            interrupted.clear()
            generation[0] += 1
            pause.configure(state="normal")
            status.set("Preparing first review…")
            Thread(target=work, args=(goal,)).start()

        def poll() -> None:
            if stop.stopped.is_set():
                for button in (approve, run, dry):
                    button.configure(state="disabled")
                status.set("Stopped. Inspect any partial changes. Restart for a new task.")
                return
            try:
                message = messages.get_nowait()
            except Empty:
                root.after(50, poll)
                return
            if isinstance(message, Result):
                approve.configure(state="disabled")
                pause.configure(state="disabled")
                saved = remember(message)
                if message.outcome is Outcome.INTERRUPTED:
                    for widget in (note, checkbox, browse, history, dry, run):
                        widget.configure(state="normal")
                    status.set(
                        f"Interrupted · {message.verified} verified steps. Inspect and close "
                        "the pad. Start a new task when ready." + saved
                    )
                    root.after(50, poll)
                    return
                reason = {
                    Outcome.COMPLETED: "Completed",
                    Outcome.EXPIRED: "Expired",
                    Outcome.FAILED: "Failed",
                    Outcome.CANCELLED: "Cancelled",
                }[message.outcome]
                status.set(
                    f"{reason} · {message.verified} verified steps. Inspect the pad and close it separately."
                    + saved
                )
                return
            review, index, expires, accepted = message
            target = review.target
            details = "Start bundled pad.py in a fresh local process."
            if target:
                details = f"PID {target.pid} · window {target.window} · control {target.control}\nBounds {target.bounds} · maximized {target.maximized}"
            if review.text:
                details += f"\nInsert {review.text!r} at the caret. Clear selections first."
            status.set(
                f"Step {index} · {review.action.value}\n{details}\nReview within {max(0, int(expires - monotonic()))} seconds."
            )

            def accept() -> None:
                approve.configure(state="disabled")
                status.set("Checking the target and verifying the result…")
                accepted.set()

            # A second click from the previous review must not advance a new step.
            current = generation[0]

            def arm() -> None:
                if (
                    not stop.stopped.is_set()
                    and not interrupted.is_set()
                    and generation[0] == current
                    and monotonic() < expires
                ):
                    approve.configure(command=accept, state="normal")

            root.after(650, arm)
            root.after(50, poll)

        def close() -> None:
            stop.stopped.set()
            root.destroy()

        def interrupt(_event=None) -> None:
            # Ends the current task only. The emergency stop below locks the agent.
            if pause.instate(["!disabled"]):
                interrupted.set()
                approve.configure(state="disabled")
                status.set("Interrupting the current step…")
                coordinator.interrupt()

        dry = ttk.Button(panel, text="Dry run", command=lambda: start(True))
        run = ttk.Button(panel, text="Start supervised task", command=lambda: start(False))
        approve = ttk.Button(panel, text="Approve this step once", state="disabled")
        pause = ttk.Button(panel, text="Interrupt step   Esc", state="disabled", command=interrupt)
        for button in (dry, run, approve, pause):
            button.pack(fill="x", pady=2)
        root.bind("<Escape>", interrupt)
        tk.Button(
            panel,
            text="Decline / STOP   Ctrl+Alt+F8",
            command=stop.emergency,
            bg="#a51b28",
            fg="white",
        ).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", close)
        poll()
        root.mainloop()
    finally:
        stop.close()
        if coordinator is not None:
            coordinator.close()


if __name__ == "__main__":
    main()
