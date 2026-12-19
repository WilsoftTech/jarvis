"""Asks local Qwen for a plan. The model sees only the request and the registry, never a screen.

The reply is constrained to a JSON schema built from the registry, then checked again by
steps.validate. Nothing the model writes can add an app, an action class or a step beyond ten.
"""

import json

from .registry import App
from .steps import CLASS, MAX_STEPS, Kind, PlanRejected, Step, validate

MAX_REQUEST_BYTES = 512
PLAN_TOKENS = 640


def schema(apps: dict[str, App]) -> dict:
    kinds = sorted({k.value for k in Kind for a in apps.values() if a.allows(CLASS[k])})
    labels = sorted({label for a in apps.values() for label in a.controls})
    step = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": kinds},
            "app": {"type": "string", "enum": sorted(apps)},
            "control": {"type": "string", "enum": ["", *labels]} if labels else {"type": "string"},
            "text": {"type": "string"},
        },
        "required": ["action", "app", "control", "text"],
    }
    return {
        "type": "object",
        "properties": {"steps": {"type": "array", "maxItems": MAX_STEPS, "items": step}},
        "required": ["steps"],
    }


def _line(app: App) -> str:
    kinds = ", ".join(k.value for k in Kind if app.allows(CLASS[k]))
    parts = [f"{app.name} ({app.title}): actions {kinds}"]
    named = [label for label in app.controls if label not in app.keys.values()]
    if named:
        parts.append("controls " + ", ".join(f'"{n}"' for n in named[:12]))
    if app.keys:
        parts.append("type keys such as " + "".join(sorted(app.keys))[:24] + ' with control ""')
    return "- " + "; ".join(parts) + "."


def system_prompt(apps: dict[str, App]) -> str:
    lines = [
        "You plan steps for a Windows assistant. Reply with JSON only.",
        "Registered apps:",
        *(_line(a) for a in apps.values()),
        'Always launch an app before any other step for it. Use "" for unused control or text.',
        "Use only the apps, actions and controls above.",
        'If the request is not about these apps, reply {"steps": []}.',
    ]
    if "notepad" in apps:
        lines.append(
            'Example: open notepad and write hi -> {"steps":[{"action":"launch","app":"notepad",'
            '"control":"","text":""},{"action":"type","app":"notepad","control":"Text editor",'
            '"text":"hi"}]}'
        )
    if "calculator" in apps:
        lines.append(
            'Example: what is 6 times 4 on the calculator -> {"steps":[{"action":"launch",'
            '"app":"calculator","control":"","text":""},{"action":"type","app":"calculator",'
            '"control":"","text":"6*4="},{"action":"read","app":"calculator",'
            '"control":"Display","text":""}]}'
        )
        lines.append(
            'For a calculation, type the whole expression ending with "=" in one step, '
            'then read "Display". Never repeat a step.'
        )
    return "\n".join(lines)


def request_allowed(request: str) -> bool:
    return (
        bool(request.strip())
        and len(request.encode("utf-8")) <= MAX_REQUEST_BYTES
        and request.isprintable()
    )


async def plan(provider, request: str, apps: dict[str, App]) -> tuple[Step, ...]:
    if not request_allowed(request):
        raise PlanRejected("Use one line of up to 512 bytes.")
    answer = await provider.generate(
        request, system=system_prompt(apps), schema=schema(apps), max_tokens=PLAN_TOKENS
    )
    if answer.truncated:
        raise PlanRejected("The plan was too long.")
    try:
        raw = json.loads(answer.text)
    except ValueError:
        raise PlanRejected("The model did not return a plan.") from None
    return validate(raw, apps)
