"""Register applications JARVIS may control. Adding or widening one needs terminal approval.

    python -m apps.backend.hands register notepad | calculator
    python -m apps.backend.hands register NAME --path EXE --title TITLE --actions launch,window
    python -m apps.backend.hands list
    python -m apps.backend.hands remove NAME

Registration grants nothing by itself: every step still needs its own approval in the
assistant, and JARVIS acts only on windows it opened in that task.
"""

import argparse
import logging
import sys
from dataclasses import replace
from pathlib import Path

from .. import emergency
from ..control.gate import Denied
from ..core.logging import configure_logging
from ..tools.__main__ import terminal_approval
from ..tools.policy import Declined, Operation, ToolGate
from .registry import (
    CLASSES,
    DEFAULT_REGISTRY,
    EXCLUDED,
    NAME,
    NAVIGATION,
    PRESETS,
    App,
    AppsUnavailable,
    classic_path_allowed,
    load,
    office,
    preset,
    save,
    validate_app,
)

log = logging.getLogger("jarvis")


class Unregistrable(Exception):
    """The app cannot be registered. The message is safe to show."""


def _signed(host, path: str) -> str:
    signer = host.call("signer", path=path)
    if signer.get("status") != "Valid" or not signer.get("subject"):
        raise Unregistrable("The program is not validly signed, so it cannot be registered.")
    return str(signer["subject"])


def from_preset(name: str, host) -> App:
    app = preset(name)
    app = replace(app, signer=_signed(host, app.launch))
    family_name = app.package.rpartition("_")[0]
    package = host.call("package", name=family_name)
    if package.get("family") == app.package and package.get("kind") in ("Store", "System"):
        return validate_app(app)
    if name == "notepad":
        # Without the Store package, Notepad is the classic signed program it launches.
        return validate_app(replace(app, package="", image=app.launch))
    raise Unregistrable(f"The {app.title} package is not installed from Microsoft.")


def from_path(name: str, path: str, title: str, actions: str, host) -> App:
    chosen = tuple(a.strip() for a in actions.split(",") if a.strip())
    if not NAME.fullmatch(name) or name in PRESETS:
        raise Unregistrable("Use a short lowercase name that is not a built-in app.")
    if not set(chosen) <= set(CLASSES) or "launch" not in chosen:
        raise Unregistrable("Actions must include launch, from: " + ", ".join(CLASSES) + ".")
    if not classic_path_allowed(path):
        raise Unregistrable(
            "Only signed programs under Windows or Program Files can be registered. "
            "Shells, script hosts, system tools and browsers never can."
        )
    if office(path) and not set(chosen) <= set(NAVIGATION):
        raise Unregistrable(
            "Office apps can only be opened and navigated (" + ", ".join(NAVIGATION) + "). "
            "Edit documents with the reversible document tools instead."
        )
    if not Path(path).is_file():
        raise Unregistrable("That program does not exist.")
    try:
        return validate_app(App(name, title, path, _signed(host, path), "", path, chosen))
    except AppsUnavailable:
        raise Unregistrable("That title or name cannot be used.") from None


def describe(app: App) -> str:
    identity = f"package {app.package}" if app.package else f"signed by {app.signer}"
    controls = f", {len(app.controls)} named controls" if app.controls else ""
    return f"{app.name} · {app.title} · {', '.join(app.actions)}{controls}\n    {app.launch} · {identity}"


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python -m apps.backend.hands", description=__doc__.split("\n")[0]
    )
    root.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY, help=argparse.SUPPRESS)
    root.add_argument("--emergency", type=Path, default=None, help=argparse.SUPPRESS)
    commands = root.add_subparsers(dest="command", required=True)
    add = commands.add_parser("register", help="Allow JARVIS to control an app, after review")
    add.add_argument("name", help="notepad, calculator or a new short name")
    add.add_argument("--path", help="Signed program under Windows or Program Files")
    add.add_argument("--title", help="Name shown in reviews")
    add.add_argument("--actions", default="launch,window", help="Comma-separated action classes")
    commands.add_parser("list", help="Show registered apps")
    commands.add_parser("remove", help="Stop JARVIS controlling an app").add_argument("name")
    return root


def main(
    arguments: list[str] | None = None, *, host_factory=None, approve=terminal_approval
) -> int:
    configure_logging("WARNING")
    options = parser().parse_args(arguments)
    if emergency.active(options.emergency):
        print(emergency.MESSAGE, file=sys.stderr)
        return emergency.EXIT_STOPPED
    try:
        apps = load(options.registry)
    except AppsUnavailable:
        print("The app registry could not be read. Fix or remove data/apps.json.", file=sys.stderr)
        return 1
    if options.command == "list":
        print("\n".join(describe(a) for a in apps.values()) or "No apps are registered.")
        return 0
    if options.command == "remove":
        if apps.pop(options.name, None) is None:
            print("That app is not registered.", file=sys.stderr)
            return 1
        save(apps, options.registry)
        log.info("app_removed")
        print(f"Removed {options.name}. JARVIS can no longer control it.")
        return 0
    if host_factory is None:
        from .host import Host

        host_factory = Host
    host = host_factory()
    try:
        if options.name in PRESETS and options.path is None:
            app = from_preset(options.name, host)
        elif options.path and options.title:
            app = from_path(options.name, options.path, options.title, options.actions, host)
        else:
            raise Unregistrable("Give --path and --title, or use notepad or calculator.")
    except Unregistrable as exc:
        print(exc, file=sys.stderr)
        return 1
    except Denied:
        print("The program could not be checked. Nothing changed.", file=sys.stderr)
        return 1
    finally:
        host.close()

    def binding() -> dict:
        current = load(options.registry).get(app.name)
        return {"app": describe(app), "current": describe(current) if current else ""}

    preview = (
        f"{describe(app)}\n"
        "JARVIS may propose these kinds of steps, only in windows it opens itself.\n"
        "Each step still needs your approval in the assistant. Never: shells, password fields,\n"
        "elevated windows, or text you typed yourself. Remove it any time with `remove`."
    )
    try:
        ToolGate().authorize(
            Operation.REGISTER,
            binding,
            f"Allow JARVIS to control {app.title}",
            preview,
            approve,
            lambda: save({**load(options.registry), app.name: app}, options.registry),
        )
    except Declined:
        print("Not registered.")
        return 1
    except Denied:
        print("The registry changed during review. Nothing changed.", file=sys.stderr)
        return 1
    log.info("app_registered")
    print(f"Registered {app.title}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["EXCLUDED", "main"]
