"""A standalone Windows scratchpad. All edits are discarded on exit."""

import ctypes as ct
import tkinter as tk
from ctypes import wintypes as w


def main() -> None:
    user = ct.WinDLL("user32", use_last_error=True)
    user.SetProcessDPIAware()
    create = user.CreateWindowExW
    create.restype = w.HWND
    create.argtypes = [
        w.DWORD,
        w.LPCWSTR,
        w.LPCWSTR,
        w.DWORD,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        w.HWND,
        w.HMENU,
        w.HINSTANCE,
        w.LPVOID,
    ]
    root = tk.Tk()
    root.title("JARVIS practice pad - disposable")
    root.geometry("380x300+40+60")
    root.update_idletasks()
    child = 0x50000000  # WS_CHILD | WS_VISIBLE
    if not create(
        0,
        "BUTTON",
        "Practice checkbox",
        child | 3,
        20,
        16,
        300,
        36,
        root.winfo_id(),
        101,
        None,
        None,
    ):
        raise ct.WinError(ct.get_last_error())
    lines = "\r\n".join(f"Practice line {i}" for i in range(1, 51))
    # WS_VSCROLL | WS_BORDER | ES_MULTILINE | ES_AUTOVSCROLL
    if not create(
        0, "EDIT", lines, child | 0x00A00044, 20, 62, 330, 210, root.winfo_id(), 102, None, None
    ):
        raise ct.WinError(ct.get_last_error())
    root.mainloop()


if __name__ == "__main__":
    main()
