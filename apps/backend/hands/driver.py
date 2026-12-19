"""Resolves steps against fresh observations and performs them on windows this task opened.

Every rule that decides what a step may touch lives here, outside the model and outside the
native host: registered identity, windows opened by this task only, no elevated or foreign
processes, no password or read-only fields, typing only into empty fields or JARVIS's own
text, and one unique control per name. Any doubt refuses.
"""

import ntpath
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

from ..control.gate import Denied
from .registry import App, Locator, image_matches
from .steps import Kind, Step

LAUNCH_SECONDS = 10
SETTLE_SECONDS = 0.6
CLOSE_SECONDS = 3
WINDOW_KINDS = {Kind.FOCUS, Kind.MAXIMIZE, Kind.MINIMIZE, Kind.RESTORE, Kind.CLOSE}
SYSCOMMAND = {Kind.MAXIMIZE: 0xF030, Kind.MINIMIZE: 0xF020, Kind.RESTORE: 0xF120}
ROLES = {
    Kind.CLICK: (
        "Button",
        "MenuItem",
        "TabItem",
        "CheckBox",
        "RadioButton",
        "Hyperlink",
        "ListItem",
    ),
    Kind.TYPE: ("Edit", "Document"),
    Kind.SCROLL_DOWN: ("Edit", "Document"),
    Kind.SCROLL_UP: ("Edit", "Document"),
    Kind.READ: ("Text",),
}
EDIT_CLASSES = ("edit", "richedit")
ES_MULTILINE, ES_PASSWORD, ES_READONLY = 0x4, 0x20, 0x800
WM_CLOSE, WM_GETTEXTLENGTH, WM_CHAR, WM_SYSCOMMAND = 0x10, 0x0E, 0x102, 0x112
EM_LINESCROLL, EM_GETFIRSTVISIBLELINE = 0xB6, 0xCE
WM_KEYDOWN, WM_KEYUP, VK_RETURN, KEYUP = 0x100, 0x101, 0x0D, 0xC0000001


class Refused(Denied):
    """A step may not run. The message is safe to show: it never includes window content."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Owned:
    app: str
    hwnd: int
    identity: tuple


@dataclass(frozen=True)
class Target:
    app: str
    hwnd: int
    identity: tuple
    runtime: str = ""
    role: str = ""
    name: str = ""
    native: int = 0
    bounds: tuple[int, int, int, int] | None = None
    multiline: bool = False
    keys: tuple[str, ...] = ()
    press: str = ""


def _launch(path: str) -> None:
    folder = ntpath.dirname(path)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")}
    subprocess.Popen(
        [path],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


class Driver:
    def __init__(
        self,
        host,
        apps: dict[str, App],
        *,
        environ=os.environ,
        launcher: Callable[[str], None] = _launch,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.host, self.apps, self.environ = host, apps, environ
        self.launcher, self.clock, self.sleep = launcher, clock, sleep
        self.owned: dict[str, Owned] = {}
        # Length JARVIS expects in each field it typed into. Unseen fields must be empty.
        self.written: dict[int, int] = {}

    # Observation ---------------------------------------------------------------------------

    def _windows(self) -> list[dict]:
        windows = self.host.call("windows").get("windows")
        if type(windows) is not list:
            raise Refused("Windows could not be listed.")
        return windows

    def identity(self, window: dict, app: App) -> tuple | None:
        """Process facts that must not change, if this window is app's and within reach."""
        frame = window.get("process") or {}
        content = window.get("content") or None
        if window.get("class") == "Windows.UI.Core.CoreWindow":
            # A packaged app's content before its frame adopts it. Never a target.
            return None
        if window.get("class") == "ApplicationFrameWindow":
            host = ntpath.join(
                self.environ.get("SystemRoot", ""), "System32", "ApplicationFrameHost.exe"
            )
            if ntpath.normcase(frame.get("image", "")) != ntpath.normcase(host) or not content:
                return None
            program = content
        else:
            program, content = frame, None
        if frame.get("limited") is not False or program.get("limited") is not False:
            return None
        if not image_matches(program.get("image", ""), app, self.environ):
            return None
        facts = (frame.get("pid"), frame.get("started"))
        return facts + ((content["pid"], content["started"]) if content else (-1, ""))

    def _owned(self, step: Step) -> tuple[Owned, dict]:
        owned = self.owned.get(step.app)
        if owned is None:
            raise Refused("JARVIS controls only windows it opened in this task.")
        for window in self._windows():
            if window.get("hwnd") == owned.hwnd:
                if self.identity(window, self.apps[step.app]) != owned.identity:
                    raise Refused("The window now belongs to a different process.")
                return owned, window
        raise Refused(f"The {self.apps[step.app].title} window is gone.")

    def _elements(self, owned: Owned) -> list[dict]:
        pid, _, content, _ = owned.identity
        elements = self.host.call("elements", hwnd=owned.hwnd, pid=pid, content=content)
        if type(elements.get("elements")) is not list:
            raise Refused("The window's controls could not be read.")
        return elements["elements"]

    @staticmethod
    def _find(elements: list[dict], where: Locator, roles: tuple[str, ...], label: str) -> dict:
        def fits(e: dict) -> bool:
            if e.get("role") not in roles or (where.role and e.get("role") != where.role):
                return False
            if where.id:
                return e.get("id") == where.id
            return str(e.get("name", "")).casefold() == where.name.casefold()

        found = [e for e in elements if fits(e)]
        if not found:
            raise Refused(f"No control named {label!r} was found.")
        if len(found) > 1:
            raise Refused(f"More than one control matched {label!r}, so JARVIS will not guess.")
        element = found[0]
        if element.get("password") is not False:
            raise Refused("JARVIS never touches password fields.")
        if element.get("enabled") is not True or not element.get("bounds"):
            raise Refused(f"{label!r} is not available right now.")
        return element

    def _locate(self, step: Step, app: App, elements: list[dict]) -> tuple[dict, str]:
        label = step.control
        if not label and step.kind in (Kind.SCROLL_DOWN, Kind.SCROLL_UP, Kind.TYPE):
            label = next((k for k, v in app.controls.items() if v.role in ROLES[Kind.TYPE]), "")
            if not label:
                raise Refused(f"{app.title} has no field registered for that.")
        where = app.controls.get(label) or Locator("", name=label)
        return self._find(elements, where, ROLES[step.kind], label), label

    def _edit(self, element: dict) -> tuple[int, bool]:
        native, style = element.get("native"), element.get("style")
        if (
            type(native) is not int
            or native <= 0
            or type(style) is not int
            or not str(element.get("nclass", "")).lower().startswith(EDIT_CLASSES)
            or style & (ES_PASSWORD | ES_READONLY)
        ):
            raise Refused("JARVIS can only type into plain, editable text fields.")
        return native, bool(style & ES_MULTILINE)

    def _length(self, native: int) -> int:
        length = self.host.call("send", hwnd=native, msg=WM_GETTEXTLENGTH, w=0, l=0).get("value")
        if type(length) is not int or length < 0:
            raise Refused("The field did not answer.")
        return length

    def resolve(self, step: Step) -> Target | None:
        app = self.apps[step.app]
        if step.kind is Kind.LAUNCH:
            if step.app in self.owned:
                raise Refused(f"{app.title} is already open in this task.")
            return None
        owned, window = self._owned(step)
        base = {"app": step.app, "hwnd": owned.hwnd, "identity": owned.identity}
        if window.get("enabled") is not True:
            raise Refused(f"{app.title} is busy, perhaps showing a dialog.")
        if step.kind in WINDOW_KINDS:
            return Target(**base)
        elements = self._elements(owned)
        if step.kind is Kind.TYPE and not step.control and app.keys:
            keys = []
            for char in step.text:
                if char not in app.keys:
                    raise Refused(f"{app.title} has no key for a character in that text.")
                label = app.keys[char]
                element = self._find(elements, app.controls[label], ROLES[Kind.CLICK], label)
                if element.get("invoke") is not True:
                    raise Refused(f"{label!r} cannot be pressed.")
                keys.append(element["runtime"])
            return Target(**base, keys=tuple(keys))
        element, _ = self._locate(step, app, elements)
        found = {
            "runtime": element["runtime"],
            "role": element["role"],
            "name": str(element.get("name", ""))[:40],
            "bounds": tuple(element["bounds"]),
        }
        if step.kind is Kind.CLICK:
            if element.get("invoke") is True:
                return Target(**base, **found, press="invoke")
            if element.get("toggle") is True:
                return Target(**base, **found, press="toggle")
            raise Refused("That control cannot be pressed.")
        if step.kind is Kind.READ:
            return Target(**base, **found)
        native, multiline = self._edit(element)
        if step.kind is Kind.TYPE:
            if "\n" in step.text and not multiline:
                raise Refused("That field takes one line only.")
            if self._length(native) != self.written.get(native, 0):
                raise Refused(
                    "That field has text JARVIS did not type. "
                    "JARVIS types only into empty fields or its own text."
                )
        return Target(**base, **found, native=native, multiline=multiline)

    # Effects -------------------------------------------------------------------------------

    def _confirm(self, target: Target) -> None:
        """A light recheck between characters or keys: same window, same process start."""
        pid, started = target.identity[0], target.identity[1]
        if self.host.call("exists", hwnd=target.hwnd).get("done") is not True:
            raise Refused("The window closed.")
        if self.host.call("process", pid=pid).get("process", {}).get("started") != started:
            raise Refused("The window now belongs to a different process.")

    def _verify_signed(self, app: App) -> None:
        signer = self.host.call("signer", path=app.launch)
        if signer.get("status") != "Valid" or signer.get("subject") != app.signer:
            raise Refused(f"{app.title}'s program is no longer signed as registered.")
        if app.package:
            name = app.package.rpartition("_")[0]
            package = self.host.call("package", name=name)
            if package.get("family") != app.package or package.get("kind") not in (
                "Store",
                "System",
            ):
                raise Refused(f"{app.title}'s package is no longer the registered one.")

    def _open(self, app: App, check: Callable[[], None]) -> str:
        self._verify_signed(app)
        before = {w.get("hwnd") for w in self._windows()}
        check()
        self.launcher(app.launch)
        deadline = self.clock() + LAUNCH_SECONDS
        candidate: tuple | None = None
        while self.clock() < deadline:
            check()
            found = None
            for window in self._windows():
                if window.get("hwnd") in before or window.get("enabled") is not True:
                    continue
                facts = self.identity(window, app)
                if facts is not None and window.get("iconic") is False:
                    found = (window["hwnd"], facts)
                    break
            # Adopt a window only once it stays the same across a short settle.
            if found is not None and found == candidate:
                self.owned[app.name] = Owned(app.name, found[0], found[1])
                return f"{app.title} opened in a new window."
            candidate = found
            self.sleep(SETTLE_SECONDS if found else 0.2)
        raise Refused(
            f"{app.title} opened no new window JARVIS could recognize, perhaps reusing one "
            "already open. JARVIS controls only windows it opens."
        )

    def _window(self, kind: Kind, target: Target, title: str, check: Callable[[], None]) -> str:
        check()
        if kind is Kind.FOCUS:
            done = self.host.call("focus", hwnd=target.hwnd).get("done") is True
            return f"{title} is in front." if done else f"Windows kept {title} in the background."
        if kind is Kind.CLOSE:
            self.host.call("post", hwnd=target.hwnd, msg=WM_CLOSE, w=0)
            until = self.clock() + CLOSE_SECONDS
            while self.clock() < until:
                if self.host.call("exists", hwnd=target.hwnd).get("done") is not True:
                    del self.owned[target.app]
                    return f"{title} closed."
                self.sleep(0.1)
            return f"Asked {title} to close. It is still open, perhaps asking to save."
        self.host.call("send", hwnd=target.hwnd, msg=WM_SYSCOMMAND, w=SYSCOMMAND[kind], l=0)
        check()
        window = next((w for w in self._windows() if w.get("hwnd") == target.hwnd), {})
        state = {Kind.MAXIMIZE: window.get("zoomed") is True, Kind.MINIMIZE: window.get("iconic") is True,
                 Kind.RESTORE: window.get("zoomed") is False and window.get("iconic") is False}  # fmt: skip
        if not state[kind]:
            raise Refused(f"{title} did not change as expected.")
        return f"{title} {kind.value}d." if kind is not Kind.MINIMIZE else f"{title} minimized."

    def _type(self, step: Step, target: Target, check: Callable[[], None]) -> str:
        if target.keys:
            for index, runtime in enumerate(target.keys):
                check()
                self._confirm(target)
                check()
                self.host.call("invoke", hwnd=target.hwnd, runtime=runtime)
                if index + 1 < len(target.keys):
                    self.sleep(0.02)
            return f"Pressed {len(target.keys)} keys."
        typed = 0
        for char in step.text:
            check()
            self._confirm(target)
            before = self._length(target.native)
            if before != self.written.get(target.native, 0):
                raise Refused("The field changed outside JARVIS. Typing stopped.")
            check()
            code = 13 if char == "\n" else ord(char)
            self.host.call("send", hwnd=target.native, msg=WM_CHAR, w=code, l=0)
            after = self._length(target.native)
            if char == "\n" and after == before:
                # Rich edit controls (Windows 11 Notepad) take Enter as a key, not a character.
                # It goes to this field only, never as global input.
                check()
                self.host.call("send", hwnd=target.native, msg=WM_KEYDOWN, w=VK_RETURN, l=1)
                self.host.call("send", hwnd=target.native, msg=WM_KEYUP, w=VK_RETURN, l=KEYUP)
                after = self._length(target.native)
            grew = after - before
            if grew not in ((1, 2) if char == "\n" else (1,)):
                self.written.pop(target.native, None)
                raise Refused(f"Typing could not be verified after {typed} characters. Stopped.")
            self.written[target.native] = after
            typed += 1
            if typed < len(step.text):
                self.sleep(0.02)
        return f"Typed {typed} characters, checked one by one."

    def _scroll(self, step: Step, target: Target, check: Callable[[], None]) -> str:
        lines = 3 if step.kind is Kind.SCROLL_DOWN else -3
        first = self.host.call("send", hwnd=target.native, msg=EM_GETFIRSTVISIBLELINE, w=0, l=0)
        check()
        self.host.call("send", hwnd=target.native, msg=EM_LINESCROLL, w=0, l=lines)
        after = self.host.call("send", hwnd=target.native, msg=EM_GETFIRSTVISIBLELINE, w=0, l=0)
        if after.get("value") == first.get("value"):
            return "Already at the edge. Nothing moved."
        return "Scrolled."

    def perform(self, step: Step, target: Target | None, check: Callable[[], None]) -> str:
        app = self.apps[step.app]
        if step.kind is Kind.LAUNCH:
            return self._open(app, check)
        if target is None:
            raise Refused("Nothing to act on.")
        if step.kind in WINDOW_KINDS:
            return self._window(step.kind, target, app.title, check)
        if step.kind is Kind.TYPE:
            return self._type(step, target, check)
        check()
        self._confirm(target)
        check()
        if step.kind is Kind.CLICK:
            self.host.call(target.press, hwnd=target.hwnd, runtime=target.runtime)
            return f"Pressed {target.name!r}."
        if step.kind is Kind.READ:
            text = str(
                self.host.call("name", hwnd=target.hwnd, runtime=target.runtime).get("name", "")
            )
            return f"{step.control} shows “{' '.join(text.split())[:120]}”."
        return self._scroll(step, target, check)
