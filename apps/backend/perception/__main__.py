"""Interactive Windows picker. No network, image files or background capture."""

import math
import sys
import tkinter as tk
from tkinter import ttk

from .. import emergency
from .session import Session, monitors
from .visual import locate


def geometry(rect):
    return f"{rect['width']} × {rect['height']} at ({rect['x']}, {rect['y']})"


class Picker:
    def __init__(self, root):
        self.root = root
        self.session = Session()
        self.image = None
        self.expiry = None
        root.title("JARVIS   /   Computer perception")
        root.geometry("780x670")
        root.minsize(560, 440)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _: self.clear())
        body = ttk.Frame(root, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Inspect one window", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            body,
            text="Choose Select, then switch to your window. Review the target here. "
            "Approve one operation and switch back to that same window. "
            "Never preview private content. Esc here cancels or clears.",
            wraplength=530,
        ).pack(anchor="w", pady=6)
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        actions.columnconfigure((0, 1), weight=1)
        self.buttons = {}
        for key, title in [
            ("select", "Select in 5s"),
            ("controls", "Inspect controls once"),
            ("preview", "Preview pixels once"),
            ("visual", "Locate once (pixels + controls)"),
            ("guide", "Guide once (pixels + controls)"),
        ]:
            button = ttk.Button(actions, text=title, command=lambda k=key: self.begin(k))
            row, column = divmod(len(self.buttons), 2)
            button.grid(row=row, column=column, sticky="ew", padx=2, pady=2)
            self.buttons[key] = button
        ttk.Button(actions, text="Cancel / clear", command=self.clear).grid(
            row=2, column=1, sticky="ew", padx=2, pady=2
        )
        self.status = tk.StringVar()
        ttk.Label(body, textvariable=self.status, wraplength=535).pack(anchor="w", pady=10)
        self.content = ttk.Frame(body)
        self.content.pack(fill="both", expand=True)
        self.begin("displays")
        self.tick()

    def reset_view(self):
        for child in self.content.winfo_children():
            child.destroy()
        self.image = None
        if self.expiry:
            self.root.after_cancel(self.expiry)
            self.expiry = None
        for key, button in self.buttons.items():
            button.configure(state="normal" if key == "select" else "disabled")

    def clear(self):
        self.session.revoke()
        self.reset_view()
        self.status.set("Cleared. No window selected.")

    def close(self):
        self.clear()
        self.root.destroy()

    def begin(self, action):
        if emergency.active():
            self.halt()
            return
        self.reset_view()
        try:
            self.session.schedule(action)
        except PermissionError:
            self.clear()
            self.status.set("Selection expired. Select again.")
            return
        self.buttons["select"].configure(state="disabled")
        self.status.set("Preparing…")

    def halt(self):
        self.clear()
        for button in self.buttons.values():
            button.configure(state="disabled")
        self.status.set(emergency.MESSAGE)

    def tick(self):
        if emergency.active():
            if not getattr(self, "halted", False):
                self.halted = True
                self.halt()
            self.root.after(75, self.tick)
            return
        try:
            result = self.session.poll()
            if result:
                self.show(result)
            elif self.session.pending:
                seconds = math.ceil(self.session.due - self.session.clock())
                self.status.set(
                    f"Switch to the target now. Keep it active. Starting in {seconds}s."
                )
            elif self.session.showing:
                self.status.set("Guide · Ctrl+Alt+F9 next · Ctrl+Alt+F10 end · 30 seconds maximum.")
            elif self.session.running:
                self.status.set(
                    "Reading once. Keep the target active. Cancel / clear stops this read."
                )
        except (RuntimeError, OSError, ValueError, tk.TclError):
            self.clear()
            self.status.set("Read stopped. Check focus, window size and access, then select again.")
        self.root.after(75, self.tick)

    def show(self, result):
        self.reset_view()
        if "displays" in result:
            self.status.set("Displays detected. Select a window to continue.")
            for index, display in enumerate(result["displays"], start=1):
                label = "primary" if display["primary"] else ""
                ttk.Label(
                    self.content, text=f"Display {index}   {geometry(display)}   {label}"
                ).pack(anchor="w")
            if "target" not in result:
                return
            target = result["target"]
            ids = ", ".join(map(str, monitors(target, result["displays"])))
            self.status.set(
                f"{target['app']}  ·  PID {target['owner']}  ·  Window {target['handle']}\n"
                f"{geometry(target)}  ·  Display {ids}\n"
                "Choose one read within 30s. Locate reads pixels and controls. "
                "Guide highlights them for up to 30s. Switch back within 5s."
            )
            for button in self.buttons.values():
                button.configure(state="normal")
        elif "ended" in result:
            self.status.set(
                "Guide ended." if result["ended"] else "No unique native controls to guide."
            )
        elif "visual" in result:
            matches = locate(result["visual"], result["edges"])
            self.status.set(
                "Unique matches in desktop pixels. Ambiguous and weak matches omitted."
                if matches
                else "No unambiguous visual matches. No target selected."
            )
            for box in matches:
                ttk.Label(
                    self.content,
                    text=f"{box.role}   {box.width} × {box.height} at ({box.x}, {box.y})",
                ).pack(anchor="w")
        elif "preview" in result:
            self.image = tk.PhotoImage(data=result["preview"], format="png")
            ttk.Label(self.content, image=self.image).pack()
            self.status.set("Window preview. Some applications render blank. Clear to discard.")
        else:
            controls = result["controls"]
            self.status.set(
                f"{len(controls)} visible controls from up to 128 nodes. No text or values."
            )
            listing = tk.Listbox(self.content, exportselection=False)
            listing.pack(fill="both", expand=True)
            for item in controls:
                enabled = "enabled" if item["enabled"] else "disabled"
                native = f" / {item['native']}" if item["native"] else ""
                listing.insert("end", f"{item['role']}{native}   {enabled}   {geometry(item)}")
        self.expiry = self.root.after(30_000, self.clear)


def main():
    if sys.platform != "win32":
        raise SystemExit("Computer perception requires Windows.")
    root = tk.Tk()
    picker = Picker(root)
    try:
        root.mainloop()
    finally:
        picker.session.revoke()


if __name__ == "__main__":
    main()
