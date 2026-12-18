"""Synthetic only. No display, window or accessibility access in automated tests."""

from types import SimpleNamespace

import pytest

from apps.backend.perception.session import (
    APPROVAL_SECONDS,
    SELECT_SECONDS,
    WORKER_SECONDS,
    Session,
    monitors,
)


def rect(x, y, width, height):
    return dict(zip(("x", "y", "width", "height"), (x, y, width, height), strict=True))


DISPLAYS = [rect(-1920, -100, 1920, 1080), rect(0, 0, 2560, 1440)]
WINDOW = {
    **rect(-60, 10, 150, 300),
    "owner": 123,
    "handle": 53,
    "app": "Fixture",
    "started": "123456",
    "thread": 6,
}


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [
        (WINDOW, [1, 2]),
        (rect(-300, -10, 300, 90), [1]),
        (rect(0, 0, 10, 10), [2]),
        (rect(0, -60, 10, 60), []),
    ],
)
def test_display_coordinates(bounds, expected):
    assert monitors(bounds, DISPLAYS) == expected


class FixtureWorker:
    def __init__(self, request):
        self.thread = SimpleNamespace(is_alive=lambda: self.waiting)
        self.waiting = False
        self.cancelled = False
        self.request = request
        self.result = {
            "select": {"target": WINDOW, "displays": DISPLAYS},
            "displays": {"displays": DISPLAYS},
            "controls": {"controls": []},
            "preview": {"preview": "synthetic"},
            "visual": {"visual": []},
        }[request["action"]]

    def cancel(self):
        self.cancelled = True


@pytest.fixture
def picker():
    state = SimpleNamespace(now=0, calls=[], waiting=False)

    def invoke(request):
        worker = FixtureWorker(request)
        worker.waiting = state.waiting
        state.calls.append(worker)
        return worker

    state.session = Session(worker=invoke, clock=lambda: state.now)
    return state


def select(picker):
    picker.session.schedule("select")
    picker.now += SELECT_SECONDS
    assert picker.session.poll()["target"] == WINDOW


@pytest.mark.parametrize("action", ["preview", "controls", "visual"])
def test_one_request_per_selection(picker, action):
    session = picker.session
    session.schedule("displays")
    assert session.poll() == {"displays": DISPLAYS}
    with pytest.raises(PermissionError):
        session.schedule(action)
    select(picker)
    session.schedule(action)
    assert session.poll() is None
    with pytest.raises(RuntimeError):
        session.schedule("select")
    picker.now += SELECT_SECONDS
    assert list(session.poll()) == [action]
    assert picker.calls[-1].request["target"] == WINDOW
    with pytest.raises(PermissionError):
        session.schedule(action)
    assert [worker.request["action"] for worker in picker.calls] == ["displays", "select", action]


def test_expired_selection_and_late_dispatch(picker):
    select(picker)
    picker.now += APPROVAL_SECONDS
    with pytest.raises(PermissionError):
        picker.session.schedule("preview")
    select(picker)
    picker.session.schedule("controls")
    picker.now += 60
    with pytest.raises(TimeoutError):
        picker.session.poll()
    assert len(picker.calls) == 2


def test_revoke_before_read(picker):
    select(picker)
    picker.session.schedule("preview")
    picker.session.revoke()
    picker.now += 10
    assert picker.session.poll() is None
    assert len(picker.calls) == 1


@pytest.mark.parametrize("stop", ["timeout", "revoke"])
@pytest.mark.parametrize("action", ["preview", "visual"])
def test_stop_worker_and_discard_late_result(picker, stop, action):
    select(picker)
    picker.waiting = True
    picker.session.schedule(action)
    picker.now += SELECT_SECONDS
    assert picker.session.poll() is None
    worker = picker.calls[-1]
    if stop == "timeout":
        picker.now += WORKER_SECONDS
        with pytest.raises(TimeoutError):
            picker.session.poll()
    else:
        picker.session.revoke()
    assert worker.cancelled
    worker.waiting = False
    assert picker.session.poll() is None
    with pytest.raises(PermissionError):
        picker.session.schedule("preview")


def test_denied_worker_result_consumes_approval(picker):
    select(picker)
    picker.waiting = True
    picker.session.schedule("preview")
    picker.now += SELECT_SECONDS
    picker.session.poll()
    worker = picker.calls[-1]
    worker.result = {"error": True}
    worker.waiting = False
    with pytest.raises(RuntimeError):
        picker.session.poll()
    with pytest.raises(PermissionError):
        picker.session.schedule("preview")
    with pytest.raises(ValueError):
        picker.session.schedule("desktop")
