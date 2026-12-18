"""Interactive local review only. No command-line action arguments."""

import sys
from queue import Empty, SimpleQueue
from threading import Thread

from .. import emergency
from .gate import Action, Denied, Gate, Review


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Computer control requires Windows.")
    import ctypes
    import tkinter as tk
    from tkinter import messagebox, ttk

    from .windows import EmergencyStop, WindowsPad

    ctypes.windll.user32.SetProcessDPIAware()
    stop = EmergencyStop()
    try:
        stop.start()
    except emergency.EmergencyActive:
        raise SystemExit(emergency.MESSAGE) from None
    except Denied:
        raise SystemExit("Cannot register Ctrl+Alt+F8. Control disabled.") from None

    try:
        root = tk.Tk()
        root.title("JARVIS | Computer control")
        root.geometry("+460+60")
        panel = ttk.Frame(root, padding=18)
        panel.pack()
        gate = Gate(WindowsPad(), stop.stopped)
        results = SimpleQueue()
        status = tk.StringVar(value="Launch a disposable pad to start.")
        action = tk.StringVar(value=Action.LAUNCH.value)
        ttk.Label(panel, text="Windows practice pad", font=("Segoe UI", 15)).pack(anchor="w")
        ttk.Label(
            panel, text="Only this session's pad is authorized. Close it to discard edits."
        ).pack(anchor="w")
        options = ttk.Combobox(
            panel, state="readonly", textvariable=action, values=[a.value for a in Action], width=42
        )
        options.pack(fill="x", pady=10)
        ttk.Label(panel, text="Typing only · 1–64 printable ASCII characters · no secrets").pack(
            anchor="w"
        )
        entry = ttk.Entry(panel)
        entry.pack(fill="x", pady=5)

        def execute(review: Review) -> None:
            try:
                gate.approve_once(review)
            except (Denied, OSError):
                results.put("Stopped or unverified. Check the pad for partial effects.")
            except Exception:  # noqa: BLE001 - fail closed without exposing worker data
                stop.stopped.set()
            else:
                results.put("Verified the requested change.")

        def request() -> None:
            selected = Action(action.get())
            try:
                review = gate.review(selected, entry.get() if selected is Action.TYPE else "")
            except (Denied, OSError):
                status.set("Check the pad, target visibility and text limits.")
                return
            target = review.target
            details = "Start bundled pad.py in a new local Python process."
            if target:
                details = f"Pad PID {target.pid} · window {target.window} · control {target.control}\nBounds {target.bounds}"
            if review.text:
                details += f"\nInsert {review.text!r} at the caret. Clear selections first."
            if selected is Action.MOVE:
                details += "\nThis moves your real pointer. Release all mouse buttons."
            if not messagebox.askyesno(
                "Approve once within 30 seconds?",
                f"{selected.value}\n{details}",
                default="no",
                parent=root,
            ):
                gate.cancel()
                status.set("Cancelled.")
                return
            entry.delete(0, "end")
            submit.configure(state="disabled")
            status.set("Running…")
            Thread(target=execute, args=(review,), daemon=True).start()

        def poll() -> None:
            if stop.stopped.is_set():
                submit.configure(state="disabled")
                status.set(
                    "Stopped. Check for partial effects. "
                    + (
                        "Clear the emergency stop, then restart."
                        if emergency.active()
                        else "Restart to enable control."
                    )
                )
                return
            try:
                status.set(results.get_nowait())
                submit.configure(state="normal")
            except Empty:
                pass
            root.after(50, poll)

        def close() -> None:
            stop.stopped.set()
            root.destroy()

        submit = ttk.Button(panel, text="Review one action", command=request)
        submit.pack(fill="x", pady=6)
        tk.Button(
            panel, text="STOP   Ctrl+Alt+F8", command=stop.stopped.set, bg="#a51b28", fg="white"
        ).pack(fill="x")
        ttk.Label(panel, textvariable=status).pack(pady=8)
        root.protocol("WM_DELETE_WINDOW", close)
        poll()
        root.mainloop()
    finally:
        stop.close()


if __name__ == "__main__":
    main()
