import logging
import sys
from dataclasses import replace
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

import pytest

from apps.backend.agent.__main__ import main
from apps.backend.agent.task import Goal, Outcome, Result, Task, plan
from apps.backend.control.gate import Action, Denied, Target
from apps.backend.core.logging import EventFormatter
from apps.backend.realtime.engine import Source


class Fixture:
    def __init__(self):
        self.stop = Event()
        self.now = 0
        self.effects = []
        self.target = Target(321, 55, 12, (1, 2, 3, 4), False)
        self.task = Task(self, self.stop, clock=lambda: self.now)

    def resolve(self, action):
        return None if action is Action.LAUNCH else self.target

    def perform(self, action, target, char, check):
        check()
        self.effects.append((action, char))


def yes(*args):
    return True


def test_dry_run_without_driver_or_logging(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["agent", "--dry-run"])
    monkeypatch.setitem(sys.modules, "apps.backend.control.windows", None)
    monkeypatch.setattr(Task, "run", lambda *args: pytest.fail("dry run attempted execution"))
    main()
    output = capsys.readouterr()
    assert len(output.out.splitlines()) == 5
    assert "Launch practice pad" in output.out
    assert not output.err
    assert plan(Goal("private", False)) == (Action.LAUNCH, Action.TYPE)


@pytest.mark.parametrize(
    "goal",
    [
        Goal(""),
        Goal("a" * 65),
        Goal("a\nb"),
        Goal("x", toggle=1),
        Goal("x", inspect_scroll="yes"),
        "shell",
    ],
)
def test_invalid_goals_have_no_effect(goal):
    fixture = Fixture()
    with pytest.raises(ValueError):
        fixture.task.run(goal, yes)
    assert not fixture.effects


def test_budget_rejected_before_first_review():
    driver = Mock()
    confirm = Mock()
    task = Task(driver, Event(), limit=4)
    assert task.run(Goal("x", inspect_scroll=True), confirm) == Result(Outcome.FAILED, 0)
    assert not driver.mock_calls and not confirm.mock_calls
    for invalid in (0, 6, True):
        with pytest.raises(ValueError):
            Task(driver, Event(), limit=invalid)


def test_verified_plan_and_no_restart(caplog):
    fixture = Fixture()
    goal = Goal("xx", inspect_scroll=True)
    consent = Mock(return_value=True)
    with caplog.at_level(logging.INFO, logger="jarvis"):
        result = fixture.task.run(goal, consent)
    assert result == Result(Outcome.COMPLETED, 5)
    assert [call.args[0].action for call in consent.call_args_list] == list(plan(goal))
    assert fixture.effects == [
        (Action.LAUNCH, ""),
        (Action.TYPE, "x"),
        (Action.TYPE, "x"),
        (Action.CLICK, ""),
        (Action.DOWN, ""),
        (Action.UP, ""),
    ]
    with pytest.raises(Denied):
        fixture.task.run(goal, yes)
    audit = "".join(EventFormatter().format(r) for r in caplog.records if r.name == "jarvis")
    assert audit.count("step_verified") == 5 and "task_completed" in audit
    assert goal.note not in audit and goal.note not in repr(goal)


@pytest.mark.parametrize("reply", [False, None, 1, "yes"])
def test_requires_literal_approval_at_every_step(reply):
    fixture = Fixture()
    result = fixture.task.run(
        Goal("x"), lambda review, index, expiry: True if index == 1 else reply
    )
    assert result == Result(Outcome.CANCELLED, 1)
    assert fixture.effects == [(Action.LAUNCH, "")]


def test_review_expiry_before_first_action():
    fixture = Fixture()

    def late(review, index, expires):
        fixture.now = expires
        return True

    assert fixture.task.run(Goal("x"), late) == Result(Outcome.EXPIRED, 0)
    assert not fixture.effects


def test_reentrant_run_cannot_consume_live_review():
    fixture = Fixture()

    def attempt_restart(review, index, expires):
        with pytest.raises(Denied):
            fixture.task.run(Goal("another"), yes)
        return True

    assert fixture.task.run(Goal("x", False), attempt_restart) == Result(Outcome.COMPLETED, 2)
    assert fixture.effects == [(Action.LAUNCH, ""), (Action.TYPE, "x")]


def test_global_deadline_caps_active_step():
    fixture = Fixture()
    perform = fixture.perform

    def slow_approval(review, index, expiry):
        fixture.now += 22
        return True

    def slow_dispatch(action, *args):
        if action is Action.DOWN:
            fixture.now += 2
        perform(action, *args)

    fixture.perform = slow_dispatch
    result = fixture.task.run(Goal("x", inspect_scroll=True), slow_approval)
    assert result == Result(Outcome.EXPIRED, 3)
    assert fixture.effects[-1] == (Action.CLICK, "")


@pytest.mark.parametrize("failure", ["changed", "uncertain", "stop"])
def test_partial_work_never_replayed(failure):
    fixture = Fixture()
    perform = fixture.perform

    def interrupt(action, *args):
        perform(action, *args)
        if action is Action.TYPE:
            if failure == "uncertain":
                raise OSError("synthetic lost response")
            if failure == "changed":
                fixture.target = replace(fixture.target, pid=1)
            else:
                fixture.stop.set()

    fixture.perform = interrupt
    result = fixture.task.run(Goal("xy"), yes)
    assert result == Result(Outcome.CANCELLED if failure == "stop" else Outcome.FAILED, 1)
    assert fixture.effects == [(Action.LAUNCH, ""), (Action.TYPE, "x")]


@pytest.fixture
def coordinator():
    from apps.backend.realtime.coordinator import Coordinator

    instance = Coordinator()
    yield instance
    instance.close()


def coordinated(coordinator):
    fixture = Fixture()
    fixture.task = Task(fixture, fixture.stop, clock=lambda: fixture.now, coordinator=coordinator)
    return fixture


def test_coordinated_task_dispatches_from_fresh_observations(coordinator):
    fixture = coordinated(coordinator)
    result = fixture.task.run(Goal("xy", inspect_scroll=True), yes)
    assert result == Result(Outcome.COMPLETED, 5)
    assert len(fixture.effects) == 6
    assert coordinator.engine.stats[Source.ACTION].delivered == 5


def test_interrupt_during_review_does_not_latch_stop(coordinator):
    fixture = coordinated(coordinator)

    def interrupt_second(review, index, expires):
        if index == 2:
            coordinator.interrupt().result(2)
            return False
        return True

    assert fixture.task.run(Goal("x"), interrupt_second) == Result(Outcome.INTERRUPTED, 1)
    assert fixture.effects == [(Action.LAUNCH, "")] and not fixture.stop.is_set()
    again = coordinated(coordinator)
    assert again.task.run(Goal("x", False), yes) == Result(Outcome.COMPLETED, 2)


def test_interrupt_mid_typing_stops_between_characters(coordinator):
    fixture = coordinated(coordinator)
    perform = fixture.perform

    def interrupt_after_first(action, target, char, check):
        perform(action, target, char, check)
        if action is Action.TYPE and char == "a":
            epoch = coordinator.epoch
            coordinator.interrupt()
            until = monotonic() + 2
            while coordinator.epoch == epoch and monotonic() < until:
                sleep(0.005)

    fixture.perform = interrupt_after_first
    assert fixture.task.run(Goal("abcd"), yes) == Result(Outcome.INTERRUPTED, 1)
    assert [e for e in fixture.effects if e[0] is Action.TYPE] == [(Action.TYPE, "a")]
    assert not fixture.stop.is_set()


def test_target_change_after_review_is_refused(coordinator):
    fixture = coordinated(coordinator)

    def move_target(review, index, expires):
        if index == 2:
            fixture.target = replace(fixture.target, bounds=(5, 5, 9, 9))
        return True

    assert fixture.task.run(Goal("x"), move_target) == Result(Outcome.FAILED, 1)
    assert fixture.effects == [(Action.LAUNCH, "")]
