"""Explicit local browser reviews. No URL or submission arguments."""

import logging
import os
import sys
from time import monotonic

from .. import emergency
from ..control.gate import Denied
from ..core.logging import configure_logging
from .policy import Proposal, Step


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Browser practice requires interactive Windows.")
    if len(sys.argv) != 1:
        raise SystemExit("Run without arguments. Use the local review window.")
    import tkinter as tk
    from tkinter import ttk

    from ..control.windows import EmergencyStop

    # The Playwright helper inherits its parent environment.
    os.environ.pop("JARVIS_API_TOKEN", None)
    try:
        from playwright.sync_api import Error

        from .workflow import run
    except ImportError:
        raise SystemExit("Run scripts/setup.ps1 -Browser first.") from None

    configure_logging("INFO")
    log = logging.getLogger("jarvis")
    stop = EmergencyStop()
    try:
        stop.start()
    except emergency.EmergencyActive:
        raise SystemExit(emergency.MESSAGE) from None
    except Denied:
        raise SystemExit("Ctrl+Alt+F8 unavailable. Close other JARVIS panels.") from None
    try:
        root = tk.Tk()
        root.title("JARVIS | Offline browser practice")
        panel = ttk.Frame(root, padding=20)
        panel.pack()
        status = tk.StringVar()
        ttk.Label(panel, textvariable=status, wraplength=460, justify="left").pack(pady=10)
        entry = ttk.Entry(panel, width=48)
        entry.insert(0, "Synthetic practice note")
        entry.pack(fill="x", pady=4)
        choice = tk.BooleanVar()
        approve = ttk.Button(panel, text="Approve once", command=lambda: choice.set(True))
        approve.pack(fill="x", pady=4)

        def decline() -> None:
            stop.stopped.set()
            choice.set(False)

        def emergency_stop() -> None:
            stop.emergency()
            choice.set(False)

        # Closing or Esc declines this panel only. The button stops every JARVIS process.
        ttk.Button(panel, text="Decline / STOP    Ctrl+Alt+F8", command=emergency_stop).pack(
            fill="x"
        )
        root.protocol("WM_DELETE_WINDOW", decline)
        root.bind("<Escape>", lambda _: decline())

        def confirm(review: Proposal) -> bool:
            if stop.stopped.is_set():
                return False
            verb = "POST " if review.step is Step.SUBMIT else ""
            details = f"{review.step.value}\n{verb}{review.url}"
            if review.note:
                details += f"\nNote = {review.note!r}"
            status.set(
                details
                + "\n\nLocal in-memory fixture only. No live delivery.\nApprove within 30 seconds."
            )
            root.deiconify()
            choice.set(False)
            approve.configure(state="disabled")

            def tick() -> None:
                nonlocal timer
                if stop.stopped.is_set() or monotonic() >= review.expires:
                    decline()
                    return
                timer = root.after(75, tick)

            timer = root.after(75, tick)
            arm = root.after(650, lambda: approve.configure(state="normal"))
            root.wait_variable(choice)
            root.after_cancel(timer)
            root.after_cancel(arm)
            approve.configure(state="disabled")
            root.withdraw()
            root.update_idletasks()
            return choice.get() and not stop.stopped.is_set()

        status.set(
            "Practice note · no secrets\nUse 1–48 letters, digits, spaces, periods, underscores or hyphens."
        )
        approve.configure(text="Review workflow")

        def watch_stop() -> None:
            nonlocal timer
            if stop.stopped.is_set():
                decline()
                return
            timer = root.after(75, watch_stop)

        timer = root.after(75, watch_stop)
        root.wait_variable(choice)
        root.after_cancel(timer)
        if not choice.get() or stop.stopped.is_set():
            root.destroy()
            return
        note = entry.get()
        entry.destroy()
        approve.configure(text="Approve once")
        log.info("task_started")
        try:
            run(note, stop.stopped, confirm)
        except ValueError:
            log.info("task_failed")
            raise SystemExit("Invalid input. Use 1–48 allowed ASCII characters.") from None
        except (Denied, Error, OSError):
            if stop.stopped.is_set():
                log.info("task_cancelled")
            else:
                log.info("task_failed")
            raise SystemExit(
                "Stopped or unverified. Check Edge availability and review timing."
            ) from None
        else:
            log.info("task_completed")
            print("Offline practice receipt verified. No live submission.")
        finally:
            root.destroy()
    finally:
        stop.close()


if __name__ == "__main__":
    main()
