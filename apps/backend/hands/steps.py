"""Typed steps and the strict check that turns untrusted model output into at most ten of them."""

from dataclasses import dataclass
from enum import StrEnum

from .registry import App

MAX_STEPS = 10
MAX_TEXT = 256
MAX_CONTROL = 40


class Kind(StrEnum):
    LAUNCH = "launch"
    FOCUS = "focus"
    MAXIMIZE = "maximize"
    MINIMIZE = "minimize"
    RESTORE = "restore"
    CLOSE = "close"
    CLICK = "click"
    TYPE = "type"
    SCROLL_DOWN = "scroll_down"
    SCROLL_UP = "scroll_up"
    READ = "read"


CLASS = {
    Kind.LAUNCH: "launch",
    Kind.FOCUS: "window",
    Kind.MAXIMIZE: "window",
    Kind.MINIMIZE: "window",
    Kind.RESTORE: "window",
    Kind.CLOSE: "window",
    Kind.CLICK: "click",
    Kind.TYPE: "type",
    Kind.SCROLL_DOWN: "scroll",
    Kind.SCROLL_UP: "scroll",
    Kind.READ: "read",
}
NEEDS_CONTROL = {Kind.CLICK, Kind.READ}


class PlanRejected(ValueError):
    """The proposal broke a rule. The message is safe to show and names no content."""


@dataclass(frozen=True)
class Step:
    kind: Kind
    app: str
    control: str = ""
    text: str = ""


def typeable(text: str) -> bool:
    return 0 < len(text) <= MAX_TEXT and all(c == "\n" or c.isprintable() for c in text)


def _step(raw: object, apps: dict[str, App]) -> Step:
    if type(raw) is not dict or not set(raw) <= {"action", "app", "control", "text"}:
        raise PlanRejected("A step had an unexpected shape.")
    values = {k: raw.get(k, "") for k in ("action", "app", "control", "text")}
    if any(type(v) is not str for v in values.values()):
        raise PlanRejected("A step had an unexpected shape.")
    try:
        kind = Kind(values["action"])
    except ValueError:
        raise PlanRejected("A step used an action JARVIS does not have.") from None
    app = apps.get(values["app"])
    if app is None:
        raise PlanRejected("A step named an app that is not registered.")
    if not app.allows(CLASS[kind]):
        raise PlanRejected(f"{app.title} is not registered for that kind of action.")
    control, text = values["control"].strip(), values["text"]
    if control and (len(control) > MAX_CONTROL or not control.isprintable()):
        raise PlanRejected("A step named a control JARVIS cannot use.")
    if kind in NEEDS_CONTROL and not control:
        raise PlanRejected("A step did not say which control to use.")
    if kind is Kind.TYPE:
        field = app.controls.get(control)
        if app.keys and (field is None or field.role not in ("Edit", "Document")):
            # Typing on a keypad app means pressing its keys, whatever display was named.
            control = ""
        if not typeable(text):
            raise PlanRejected("A step had text JARVIS cannot type (1 to 256 characters).")
        if not control and not app.keys:
            raise PlanRejected("A step did not say where to type.")
        return Step(kind, app.name, control, text)
    return Step(kind, app.name, control if kind in NEEDS_CONTROL else "", "")


def validate(raw: object, apps: dict[str, App]) -> tuple[Step, ...]:
    """Every step valid, at most ten, and each app opened before anything else uses it."""
    if type(raw) is not dict or set(raw) != {"steps"} or type(raw["steps"]) is not list:
        raise PlanRejected("The plan had an unexpected shape.")
    if len(raw["steps"]) > MAX_STEPS:
        raise PlanRejected(f"The plan had more than {MAX_STEPS} steps.")
    steps = tuple(_step(item, apps) for item in raw["steps"])
    opened: set[str] = set()
    for step in steps:
        if step.kind is Kind.LAUNCH:
            if step.app in opened:
                raise PlanRejected("The plan opened the same app twice.")
            opened.add(step.app)
        elif step.app not in opened:
            raise PlanRejected("The plan used an app before opening it.")
    return steps


def quoted(text: str, limit: int | None = 60) -> str:
    shown = text.replace("\n", " ⏎ ")
    if limit is not None and len(shown) > limit:
        shown = shown[: limit - 1] + "…"
    return "“" + shown + "”"


def describe(step: Step, apps: dict[str, App], *, full: bool = False) -> str:
    """One line for the panel. The review uses full=True, so typed text is shown exactly."""
    title = apps[step.app].title
    match step.kind:
        case Kind.LAUNCH:
            return f"Open {title}"
        case Kind.CLICK:
            return f"Click {quoted(step.control)} in {title}"
        case Kind.TYPE:
            where = f"{quoted(step.control)} in {title}" if step.control else title
            return f"Type {quoted(step.text, None if full else 60)} into {where}"
        case Kind.READ:
            return f"Read {quoted(step.control)} in {title}"
        case Kind.SCROLL_DOWN | Kind.SCROLL_UP:
            return f"Scroll {step.kind.value.removeprefix('scroll_')} three lines in {title}"
        case _:
            return f"{step.kind.value.capitalize()} the {title} window"
