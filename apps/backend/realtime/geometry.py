"""Isolated Windows monitor geometry worker. No window, pixel or input APIs."""

import ctypes
import json
import sys
from ctypes import wintypes


def main() -> int:
    user = ctypes.WinDLL("user32")
    user.SetThreadDpiAwarenessContext.restype = wintypes.HANDLE
    if not user.SetThreadDpiAwarenessContext(wintypes.HANDLE(-4)):
        return 1
    callback = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )
    user.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, callback, wintypes.LPARAM]
    screens = []

    @callback
    def collect(monitor, dc, bounds, data):
        rect = bounds.contents
        screens.append(
            {
                "x": rect.left,
                "y": rect.top,
                "width": rect.right - rect.left,
                "height": rect.bottom - rect.top,
                "primary": rect.left == rect.top == 0,
            }
        )
        return True

    for line in sys.stdin.buffer:
        screens.clear()
        if line != b"displays\n" or not user.EnumDisplayMonitors(None, None, collect, 0):
            return 1
        print(json.dumps({"displays": screens}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
