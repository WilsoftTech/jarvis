"""Typed background actions. None of them changes files, controls the desktop or sends data.

A job is an action, its arguments and a trigger. The operator approves that exact
combination once. The approval is stored as a digest, rebuilt from the stored job before
every run and compared, so a job whose definition changed or whose grant was revoked
cannot run. Workspace arguments are revalidated through the Phase 12 workspace on each run.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..memory.store import MemoryRejected, validate_text
from ..tools import coding
from ..tools.policy import OutOfScope, Unsupported, binding_digest
from ..tools.workspace import Workspace, sha256
from .schedule import Trigger

MAX_NAME = 60
MAX_MESSAGE = 200
_NAME = re.compile(r"[^\x00-\x1f\x7f]{1,60}")


class Action(StrEnum):
    NOTIFY = "notify"
    SEARCH_COUNT = "search_count"


@dataclass(frozen=True)
class Notice:
    title: str
    text: str


def validate_name(name: object) -> str:
    if type(name) is not str:
        raise Unsupported(f"Name the job with 1 to {MAX_NAME} characters")
    name = " ".join(name.split())
    if not _NAME.fullmatch(name) or not name.isprintable():
        raise Unsupported(f"Name the job with 1 to {MAX_NAME} printable characters")
    return name


def _message(text: object) -> str:
    try:
        text = validate_text(text)
    except MemoryRejected as exc:
        raise Unsupported(str(exc)) from None
    if len(text) > MAX_MESSAGE:
        raise Unsupported(f"Keep the message to {MAX_MESSAGE} characters")
    return text


def open_workspace(root: object) -> Workspace:
    if type(root) is not str or not root:
        raise OutOfScope("Choose a folder with --workspace")
    return Workspace(Path(root))


def validate_action(action: Action | str, arguments: object) -> tuple[Action, dict]:
    """Canonical arguments. Workspace folders are stored as resolved absolute paths."""
    try:
        action = Action(action)
    except ValueError:
        raise Unsupported("Unknown action") from None
    if type(arguments) is not dict:
        raise Unsupported("Action arguments must be an object")
    if action is Action.NOTIFY:
        if set(arguments) != {"message"}:
            raise Unsupported("A reminder needs a message")
        return action, {"message": _message(arguments["message"])}
    if set(arguments) != {"workspace", "query"}:
        raise Unsupported("A search needs a workspace and text to find")
    query = arguments["query"]
    if type(query) is not str or not 1 <= len(query) <= coding.MAX_QUERY or not query.isprintable():
        raise Unsupported(f"Search for 1 to {coding.MAX_QUERY} printable characters")
    _message(query)
    return action, {"workspace": str(open_workspace(arguments["workspace"]).root), "query": query}


def validate_file_trigger(arguments: dict) -> dict:
    workspace = open_workspace(arguments.get("workspace"))
    _, name = workspace.resolve(arguments.get("path"))
    return {"workspace": str(workspace.root), "path": name}


def grant_digest(
    name: str, action: Action, arguments: dict, trigger: Trigger, trigger_arguments: dict
) -> str:
    """Everything a run depends on. Changing any part needs a new approval."""
    return binding_digest(
        {
            "name": name,
            "action": action.value,
            "arguments": arguments,
            "trigger": trigger.value,
            "trigger_arguments": trigger_arguments,
        }
    )


def fingerprint(arguments: dict) -> str:
    """Content hash of a watched file, or `missing`. Path checks run every time."""
    workspace = open_workspace(arguments["workspace"])
    try:
        return sha256(workspace.read_bytes(arguments["path"]))
    except OutOfScope as exc:
        if str(exc) == "That path does not exist":
            return "missing"
        raise


def execute(
    name: str, action: Action, arguments: dict, check: Callable[[], None], note: str = ""
) -> Notice:
    """Read-only work, then a notice. `check` raises if the run was stopped or cancelled."""
    suffix = f" ({note})" if note else ""
    if action is Action.NOTIFY:
        return Notice(name, arguments["message"] + suffix)
    workspace = open_workspace(arguments["workspace"])
    check()
    matches = coding.search(workspace, arguments["query"])
    files = len({match.path for match in matches})
    count = f"{len(matches)}+" if len(matches) >= coding.MAX_MATCHES else str(len(matches))
    return Notice(
        name,
        f"{count} matches in {files} files for {arguments['query']!r} in "
        f"{workspace.root.name}{suffix}",
    )
