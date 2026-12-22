"""Which spoken sentences ask for an application task rather than an answer.

A sentence counts only when it starts with a fixed action phrase and names an app the
operator registered. It is then handed to the same planner and per-step click approval as a
typed task. Speech never approves a step. Anything else stays a spoken answer.
"""

import re

from .registry import App

MAX_REQUEST_CHARS = 512
_LEAD = re.compile(
    r"^(?:hey jarvis[ ,]*)?(?:please |can you |could you |would you )*"
    r"(?P<request>(?:open|launch|start|run|type|write|enter|press|click|close|switch to|go to|in)\b.*)$",
    re.IGNORECASE,
)


def _names(app: App) -> set[str]:
    return {n.casefold() for n in (app.name, app.title) if n and n.strip()}


def task_request(text: str, apps: dict[str, App]) -> str | None:
    """The request to plan, or None when the sentence is not an app task."""
    words = " ".join(text.split()).strip(" .!?")
    match = _LEAD.fullmatch(words)
    if match is None or not apps or len(words) > MAX_REQUEST_CHARS:
        return None
    lowered = f" {re.sub(r'[^a-z0-9]+', ' ', words.casefold())} "
    for app in apps.values():
        for name in _names(app):
            if f" {re.sub(r'[^a-z0-9]+', ' ', name).strip()} " in lowered:
                return words[match.start("request") :]
    return None
