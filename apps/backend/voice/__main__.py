"""Visible one-turn Windows voice panel. Starts and returns muted."""

import asyncio
import sys

from .. import emergency
from .session import Session, Stage
from .windows import SpeechError


async def panel() -> None:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("JARVIS | Voice")
    body = ttk.Frame(root, padding=20)
    body.pack()
    ttk.Label(body, text="One voice turn", font=("Segoe UI", 16)).pack(anchor="w")
    ttk.Label(
        body,
        text="Wait for Listening, say Hey Jarvis, then wait for the second prompt.\nCommands · hello, what time is it, what is the date, help, cancel.\nLocal AI · review your question before sending. Avoid secrets.",
    ).pack(anchor="w", pady=8)
    status = tk.StringVar(value=Stage.MUTED.value)
    detail = tk.StringVar()
    indicator = ttk.Label(body, textvariable=status, font=("Segoe UI", 11, "bold"))
    indicator.pack(anchor="w", pady=4)
    ttk.Label(body, textvariable=detail, wraplength=410, justify="left").pack(anchor="w")
    decision = None
    closing = False
    active = None

    def notify(stage: Stage) -> None:
        status.set(stage.value)
        mic = stage in (Stage.START, Stage.WAKE, Stage.NEXT, Stage.COMMAND, Stage.DICTATE)
        indicator.configure(foreground="#ab1930" if mic else "#205e4c")

    session = Session(notify)

    async def review(question: str) -> bool:
        nonlocal decision
        decision = asyncio.get_running_loop().create_future()
        detail.set(f"Recognized question\n{question}")
        send.configure(state="normal")
        try:
            return await decision
        finally:
            decision = None
            detail.set("")
            send.configure(state="disabled")

    def approve() -> None:
        if decision is not None and not decision.done():
            decision.set_result(True)

    def start(ai: bool) -> None:
        nonlocal active
        if active is not None or closing or emergency.active():
            return
        detail.set("")
        for button in (commands, model):
            button.configure(state="disabled")
        active = session.listen(review if ai else None)

    def mute() -> None:
        if active and not active.done():
            session.mute()
            status.set("Stopping…")
            detail.set("")

    def close() -> None:
        nonlocal closing
        closing = True
        mute()

    commands = ttk.Button(
        body, text="Enable microphone once · commands", command=lambda: start(False)
    )
    model = ttk.Button(body, text="Enable microphone once · local AI", command=lambda: start(True))
    send = ttk.Button(
        body, text="Send reviewed question to local Ollama", command=approve, state="disabled"
    )
    for button in (commands, model, send):
        button.pack(fill="x", pady=3)
    tk.Button(body, text="Mute / interrupt   Esc", bg="#a51b28", fg="white", command=mute).pack(
        fill="x", pady=4
    )
    root.bind("<Escape>", lambda _: mute())
    root.bind("<Unmap>", lambda event: mute() if event.widget is root else None)
    root.protocol("WM_DELETE_WINDOW", close)
    stopped = False
    try:
        while not closing:
            if not stopped and emergency.active():
                stopped = True
                mute()
                for button in (commands, model, send):
                    button.configure(state="disabled")
                status.set("Emergency stop")
            root.update()
            if active and active.done():
                try:
                    detail.set(active.result())
                except asyncio.CancelledError:
                    detail.set("Interrupted.")
                except TimeoutError:
                    detail.set("Turn timed out.")
                except (SpeechError, OSError):
                    detail.set("Unavailable. Check English speech, devices or local AI setup.")
                notify(Stage.MUTED)
                active = None
                if stopped:
                    detail.set(emergency.MESSAGE)
                for button in () if stopped else (commands, model):
                    button.configure(state="normal")
            await asyncio.sleep(0.03)
    finally:
        if active:
            session.mute()
            await asyncio.gather(active, return_exceptions=True)
        root.destroy()


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Voice requires interactive Windows.")
    asyncio.run(panel())


if __name__ == "__main__":
    main()
