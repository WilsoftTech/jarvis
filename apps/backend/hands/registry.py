"""Applications the operator registered for control, and the rules for recognizing them.

The registry lives in data/apps.json. Only an interactive terminal review adds or widens an
entry. A missing file means nothing is registered. A file that does not validate makes every
task fail closed. Registration records what the app is (signed path or Windows package) and
which classes of action it allows. Model output can never add an app or an action class.
"""

import json
import ntpath
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..core.config import HOME

DEFAULT_REGISTRY = HOME / "data" / "apps.json"
FORMAT = 1
CLASSES = ("launch", "window", "click", "type", "scroll", "read")
MICROSOFT = "8wekyb3d8bbwe"
NAME = re.compile(r"[a-z][a-z0-9-]{1,31}")

# Shells, script hosts, system tools and browsers are never controllable, whatever is asked.
EXCLUDED = frozenset(
    {
        "powershell.exe", "pwsh.exe", "powershell_ise.exe", "cmd.exe", "conhost.exe",
        "openconsole.exe", "windowsterminal.exe", "wt.exe", "wsl.exe", "bash.exe", "wscript.exe",
        "cscript.exe", "mshta.exe", "rundll32.exe", "regsvr32.exe", "msiexec.exe", "regedit.exe",
        "reg.exe", "taskmgr.exe", "mmc.exe", "control.exe", "systemsettings.exe", "explorer.exe",
        "schtasks.exe", "sc.exe", "python.exe", "pythonw.exe", "py.exe", "node.exe", "java.exe",
        "javaw.exe", "msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe",
        "iexplore.exe", "consent.exe", "credentialuibroker.exe", "lsass.exe", "winlogon.exe",
        "jarvis-desktop.exe", "msedgewebview2.exe", "applicationframehost.exe",
    }
)  # fmt: skip


# Office documents are edited only through the reversible Phase 12 tools. JARVIS may open and
# navigate Office windows, never click, type into or read them (operator decision, ADR 019).
OFFICE = frozenset(
    {"winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe", "onenote.exe", "msaccess.exe",
     "mspub.exe", "visio.exe", "winproj.exe"}
)  # fmt: skip
NAVIGATION = ("launch", "window", "scroll")


def office(path: str) -> bool:
    return ntpath.basename(path).lower() in OFFICE


class AppsUnavailable(Exception):
    """The registry could not be read or did not validate. Nothing may run."""


@dataclass(frozen=True)
class Locator:
    """How a named control is found: its role plus its name or automation ID."""

    role: str
    name: str = ""
    id: str = ""


@dataclass(frozen=True)
class App:
    name: str
    title: str
    launch: str
    signer: str
    package: str
    image: str
    actions: tuple[str, ...]
    controls: dict[str, Locator] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)

    def allows(self, action_class: str) -> bool:
        return action_class in self.actions


def _printable(value: object, limit: int) -> bool:
    return type(value) is str and 0 < len(value) <= limit and value.isprintable()


def protected_roots(environ=os.environ) -> list[str]:
    """Folders a standard user cannot write. Apps elsewhere could be swapped underneath us."""
    roots = [environ.get("SystemRoot", ""), environ.get("ProgramFiles", "")]
    roots.append(environ.get("ProgramFiles(x86)", ""))
    return [ntpath.normcase(ntpath.normpath(r)) + "\\" for r in roots if r]


def classic_path_allowed(path: str, environ=os.environ) -> bool:
    if not ntpath.isabs(path) or ntpath.basename(path).lower() in EXCLUDED:
        return False
    normal = ntpath.normcase(ntpath.normpath(path))
    if not normal.endswith(".exe") or "\\windowsapps\\" in normal:
        return False
    return any(normal.startswith(root) for root in protected_roots(environ))


def package_image(path: str, app: App, environ=os.environ) -> bool:
    """True if path is app's executable inside its protected WindowsApps package folder."""
    base = environ.get("ProgramFiles", "")
    if not base or not app.package:
        return False
    name, _, publisher = app.package.rpartition("_")
    folder = re.escape(ntpath.normcase(ntpath.join(base, "WindowsApps"))) + r"\\"
    pattern = folder + re.escape(name.lower()) + r"_[0-9.]+_[a-z0-9]+__" + re.escape(publisher)
    pattern += r"\\" + re.escape(ntpath.normcase(app.image))
    return re.fullmatch(pattern, ntpath.normcase(ntpath.normpath(path))) is not None


def image_matches(path: str, app: App, environ=os.environ) -> bool:
    if not path or ntpath.basename(path).lower() in EXCLUDED - {"applicationframehost.exe"}:
        return False
    if app.package:
        return package_image(path, app, environ)
    return ntpath.normcase(ntpath.normpath(path)) == ntpath.normcase(app.image)


def validate_app(app: App) -> App:
    actions = tuple(a for a in CLASSES if a in app.actions)
    if (
        not NAME.fullmatch(app.name)
        or not _printable(app.title, 40)
        or not _printable(app.launch, 260)
        or not _printable(app.signer, 400)
        or not _printable(app.image, 260)
        or type(app.package) is not str
        or len(actions) != len(set(app.actions))
        or "launch" not in actions
        or len(app.controls) > 64
        or len(app.keys) > 32
    ):
        raise AppsUnavailable
    if (office(app.launch) or office(app.image)) and not set(actions) <= set(NAVIGATION):
        raise AppsUnavailable
    if app.package and not re.fullmatch(r"[A-Za-z0-9.-]{3,50}_[a-z0-9]{13}", app.package):
        raise AppsUnavailable
    if not app.package and app.image != app.launch:
        raise AppsUnavailable
    for label, where in app.controls.items():
        if not (_printable(label, 40) and _printable(where.role, 20)) or not (
            where.name or where.id
        ):
            raise AppsUnavailable
    for key, label in app.keys.items():
        if len(key) != 1 or not key.isprintable() or label not in app.controls:
            raise AppsUnavailable
    return App(app.name, app.title, app.launch, app.signer, app.package, app.image, actions,
               dict(app.controls), dict(app.keys))  # fmt: skip


def _decode(item: object) -> App:
    if type(item) is not dict:
        raise AppsUnavailable
    try:
        controls = {k: Locator(**v) for k, v in item.pop("controls", {}).items()}
        return validate_app(App(**{**item, "actions": tuple(item["actions"])}, controls=controls))
    except (TypeError, KeyError, AttributeError):
        raise AppsUnavailable from None


def load(path: Path = DEFAULT_REGISTRY) -> dict[str, App]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise AppsUnavailable from None
    if type(raw) is not dict or raw.get("format") != FORMAT or type(raw.get("apps")) is not list:
        raise AppsUnavailable
    apps = [_decode(item) for item in raw["apps"]]
    if len({a.name for a in apps}) != len(apps) or len(apps) > 32:
        raise AppsUnavailable
    return {a.name: a for a in apps}


def save(apps: dict[str, App], path: Path = DEFAULT_REGISTRY) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"format": FORMAT, "apps": [asdict(validate_app(a)) for a in apps.values()]}
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _digits(names: dict[str, str]) -> tuple[dict[str, Locator], dict[str, str]]:
    controls, keys = {}, {}
    for key, (label, ident) in names.items():
        controls[label] = Locator("Button", id=ident)
        keys[key] = label
    return controls, keys


CALCULATOR_KEYS = {
    **{str(n): (w, f"num{n}Button") for n, w in enumerate(
        ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"])},
    "+": ("Plus", "plusButton"),
    "-": ("Minus", "minusButton"),
    "*": ("Multiply by", "multiplyButton"),
    "/": ("Divide by", "divideButton"),
    "=": ("Equals", "equalButton"),
    ".": ("Decimal separator", "decimalSeparatorButton"),
    "%": ("Percent", "percentButton"),
}  # fmt: skip


def preset(name: str, environ=os.environ) -> App:
    """Known definitions. The caller still verifies the signer and package on this machine."""
    system = ntpath.join(environ.get("SystemRoot", r"C:\Windows"), "System32")
    if name == "notepad":
        launch = ntpath.join(system, "notepad.exe")
        return App("notepad", "Notepad", launch, "", f"Microsoft.WindowsNotepad_{MICROSOFT}",
                   r"Notepad\Notepad.exe", ("launch", "window", "type", "scroll"),
                   {"Text editor": Locator("Document", name="Text editor")})  # fmt: skip
    if name == "calculator":
        controls, keys = _digits(CALCULATOR_KEYS)
        controls["Display"] = Locator("Text", id="CalculatorResults")
        controls["Clear"] = Locator("Button", id="clearButton")
        return App("calculator", "Calculator", ntpath.join(system, "calc.exe"), "",
                   f"Microsoft.WindowsCalculator_{MICROSOFT}", "CalculatorApp.exe",
                   ("launch", "window", "click", "type", "read"), controls, keys)  # fmt: skip
    raise KeyError(name)


PRESETS = ("notepad", "calculator")
