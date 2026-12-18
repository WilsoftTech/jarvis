from dataclasses import replace
from threading import Event

import pytest

from apps.backend.control.gate import Action, Denied, Gate, Target


class Fake:
    def __init__(self):
        self.target = Target(21, 30, 40, (1, 2, 3, 4), False)
        self.effects = []
        self.now = 0
        self.stop = Event()
        self.gate = Gate(self, self.stop, lambda: self.now)

    def resolve(self, action):
        return None if action is Action.LAUNCH else self.target

    def perform(self, action, target, char, check):
        check()
        self.effects.append((action, target, char))


@pytest.mark.parametrize("action", list(Action))
def test_review_cancel_and_one_use(action):
    fake = Fake()
    text = "x" if action is Action.TYPE else ""
    first = fake.gate.review(action, text)
    fake.gate.cancel()
    with pytest.raises(Denied):
        fake.gate.approve_once(first)
    second = fake.gate.review(action, text)
    with pytest.raises(Denied):
        fake.gate.approve_once(replace(second, text="changed"))
    assert not fake.effects
    fake.gate.approve_once(second)
    with pytest.raises(Denied):
        fake.gate.approve_once(second)
    assert fake.effects == [(action, second.target, text)]


@pytest.mark.parametrize(
    "action,text",
    [
        ("shell", ""),
        (Action.LAUNCH, "program.exe"),
        (Action.CLICK, "extra"),
        (Action.TYPE, ""),
        (Action.TYPE, "a" * 65),
        (Action.TYPE, "a\rb"),
        (Action.TYPE, "\x1b"),
        (Action.TYPE, "é"),
    ],
)
def test_reject_invalid_requests(action, text):
    fake = Fake()
    with pytest.raises(Denied):
        fake.gate.review(action, text)
    assert not fake.effects


@pytest.mark.parametrize(
    "change",
    [{"pid": 22}, {"window": 31}, {"control": 41}, {"bounds": (2, 3, 4, 5)}, {"maximized": True}],
)
def test_changed_target_consumes_review(change):
    fake = Fake()
    review = fake.gate.review(Action.CLICK)
    fake.target = replace(fake.target, **change)
    with pytest.raises(Denied):
        fake.gate.approve_once(review)
    fake.target = review.target
    with pytest.raises(Denied):
        fake.gate.approve_once(review)
    assert not fake.effects


def test_replaced_and_expired_reviews():
    fake = Fake()
    first = fake.gate.review(Action.TYPE, "synthetic-secret")
    assert "synthetic-secret" not in repr(first)
    current = fake.gate.review(Action.CLICK)
    with pytest.raises(Denied):
        fake.gate.approve_once(first)
    fake.now = 30
    with pytest.raises(Denied):
        fake.gate.approve_once(current)
    assert not fake.effects


@pytest.mark.parametrize("reason", ["stop", "timeout", "retarget"])
def test_interrupted_sequence(reason):
    fake = Fake()
    perform = fake.perform

    def interrupt(*args):
        perform(*args)
        if reason == "stop":
            fake.stop.set()
        elif reason == "timeout":
            fake.now += 6
        else:
            fake.target = replace(fake.target, pid=99)

    fake.perform = interrupt
    review = fake.gate.review(Action.TYPE, "abc")
    with pytest.raises(Denied):
        fake.gate.approve_once(review)
    assert fake.effects == [(Action.TYPE, review.target, "a")]
    if reason == "stop":
        with pytest.raises(Denied):
            fake.gate.review(Action.LAUNCH)


def test_stop_during_resolution_prevents_dispatch():
    fake = Fake()
    review = fake.gate.review(Action.MOVE)

    def resolve(action):
        fake.stop.set()
        return fake.target

    fake.resolve = resolve
    with pytest.raises(Denied):
        fake.gate.approve_once(review)
    assert not fake.effects


def test_abort_ends_one_dispatch_without_latching_stop():
    fixture = Fake()
    abort = Event()
    perform = fixture.perform

    def interrupt(action, target, char, check):
        perform(action, target, char, check)
        abort.set()

    fixture.perform = interrupt
    with pytest.raises(Denied):
        fixture.gate.approve_once(fixture.gate.review(Action.TYPE, "abc"), abort=abort)
    assert [effect[2] for effect in fixture.effects] == ["a"]
    assert not fixture.stop.is_set()
    fixture.perform = perform
    fixture.gate.approve_once(fixture.gate.review(Action.CLICK))
    assert fixture.effects[-1][0] is Action.CLICK
