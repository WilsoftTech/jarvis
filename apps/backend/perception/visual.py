"""Read-only visual corroboration. Never select a best guess from duplicates."""

from collections import Counter
from dataclasses import dataclass

ROLES = {"Button", "CheckBox", "RadioButton", "Edit", "ComboBox", "List", "Hyperlink", "Slider"}
NATIVE = {"Button": "Button", "Edit": "Edit", "ComboBox": "ComboBox", "ListBox": "List"}


@dataclass(frozen=True)
class Location:
    role: str
    x: int
    y: int
    width: int
    height: int

    def overlaps(self, other: "Location") -> bool:
        return (
            self.x < other.x + other.width
            and other.x < self.x + self.width
            and self.y < other.y + other.height
            and other.y < self.y + self.height
        )


def _matches(controls: list[dict], edges: list[list[int]]) -> list[tuple[Location, dict]]:
    """Return unique enabled roles with four supported edges in physical desktop pixels."""
    if len(controls) != len(edges) or len(controls) >= 128:
        return []
    candidates = []
    supported = []
    for item, hits in zip(controls, edges, strict=True):
        role = item["role"].removeprefix("ControlType.")
        native = NATIVE.get(item["native"])
        if role in {"Pane", "Custom"} and native:
            role = native
        if role not in ROLES:
            continue
        if (
            native
            and native != role
            and not (native == "Button" and role in {"CheckBox", "RadioButton"})
        ):
            return []
        box = Location(role, item["x"], item["y"], item["width"], item["height"])
        candidates.append(box)
        if (
            item["enabled"] is True
            and min(box.width, box.height) >= 12
            and len(hits) == 4
            and all(type(count) is int and 5 <= count <= 7 for count in hits)
        ):
            supported.append((box, item))
    counts = Counter(box.role for box in candidates)
    return [
        (box, item)
        for box, item in supported
        if counts[box.role] == 1
        and not any(box.overlaps(other) for other in candidates if other is not box)
    ]


def locate(controls: list[dict], edges: list[list[int]]) -> list[Location]:
    return [box for box, _ in _matches(controls, edges)]


def guide_steps(controls: list[dict], edges: list[list[int]]) -> list[dict]:
    """Keep exact, unique native child matches in top-to-bottom reading order."""
    steps = []
    for _, item in _matches(controls, edges):
        child = item.get("child")
        if type(child) is int and child and item["native"] in NATIVE:
            steps.append(
                {key: item[key] for key in ("child", "native", "x", "y", "width", "height")}
            )
    if len({step["child"] for step in steps}) != len(steps):
        return []
    return sorted(steps, key=lambda step: (step["y"], step["x"]))[:4]
