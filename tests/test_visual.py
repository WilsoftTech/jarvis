"""Synthetic visual evidence only. No calls into the Windows desktop."""

import pytest

from apps.backend.perception.visual import Location, guide_steps, locate

BUTTON = {
    "role": "ControlType.Pane",
    "native": "Button",
    "enabled": True,
    "x": -1200,
    "y": -70,
    "width": 120,
    "height": 32,
}
EDIT = dict(BUTTON, role="ControlType.Edit", native="Edit", x=-750)
STRONG = [5, 6, 7, 5]


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_preserve_physical_bounds(scale):
    box = {
        key: int(value * scale) if type(value) is int else value for key, value in BUTTON.items()
    }
    assert locate([box], [STRONG]) == [
        Location("Button", box["x"], box["y"], box["width"], box["height"])
    ]


@pytest.mark.parametrize("hits", [[0] * 4, [7, 4, 7, 7], [6] * 3, [7, 7, 7, 8], [7, 7, 7, True]])
def test_abstain_on_blank_weak_or_invalid_edges(hits):
    assert locate([BUTTON], [hits]) == []


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": False},
        {"width": 11},
        {"height": 0},
        {"role": "ControlType.Edit"},
        {"native": ""},
        {"role": "ControlType.Text"},
    ],
)
def test_unsupported_or_conflicting_control(change):
    assert locate([BUTTON | change], [STRONG]) == []


def test_duplicates_never_ranked_by_pixel_strength():
    duplicate = BUTTON | {"x": -1000}
    assert locate([BUTTON, duplicate, EDIT], [STRONG, [0] * 4, STRONG]) == [
        Location("Edit", -750, -70, 120, 32)
    ]


def test_overlapping_controls_and_incomplete_evidence():
    assert not locate([BUTTON, EDIT | {"x": -1100}], [STRONG, STRONG])
    assert not locate([BUTTON, EDIT], [STRONG])
    assert not locate([BUTTON] * 127 + [EDIT], [STRONG] * 128)


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_guide_preserves_physical_origin_and_filters_metadata(scale):
    items = [
        {key: int(value * scale) if type(value) is int else value for key, value in item.items()}
        for item in (EDIT, BUTTON)
    ]
    items[0].update(child=99, label="private")
    items[1].update(child=10)
    steps = guide_steps(items, [STRONG, STRONG])
    assert [item["child"] for item in steps] == [10, 99]
    assert steps[0]["x"] == int(-1200 * scale)
    assert "private" not in repr(steps)
    items[1]["child"] = 99
    assert not guide_steps(items, [STRONG, STRONG])


def test_guide_abstains_for_weak_duplicate_or_non_native_matches():
    assert not guide_steps([BUTTON], [STRONG])
    assert not guide_steps([BUTTON | {"child": 4}], [[0] * 4])
    assert not guide_steps([BUTTON | {"child": 4}, BUTTON | {"child": 5, "x": -700}], [STRONG] * 2)
    assert not guide_steps(
        [BUTTON | {"child": 5, "native": "", "role": "ControlType.Button"}], [STRONG]
    )
