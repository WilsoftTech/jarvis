import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from threading import Event

import pytest

from apps.backend.automation import __main__ as cli
from apps.backend.automation.actions import (
    Action,
    Notice,
    execute,
    grant_digest,
    validate_action,
    validate_file_trigger,
    validate_name,
)
from apps.backend.automation.notify import NotifyError
from apps.backend.automation.runner import COOLDOWN, AlreadyRunning, Runner, single_instance
from apps.backend.automation.schedule import (
    Trigger,
    first_due,
    next_due,
    parse_clock,
    quiet,
    validate,
)
from apps.backend.automation.store import MAX_JOBS, JobStore, Outcome, State
from apps.backend.tools.policy import OutOfScope, Unsupported

ZONE = timezone(timedelta(hours=3))
NOON = int(datetime(2026, 12, 18, 12, 0, tzinfo=ZONE).timestamp())


class Clock:
    def __init__(self, now: float = NOON) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        return self.now


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.notices: list[Notice] = []
        self.fail = fail
        self.before = None

    def show(self, notice: Notice) -> None:
        if self.before:
            self.before()
        if self.fail:
            raise NotifyError
        self.notices.append(notice)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return JobStore(tmp_path / "data" / "automation.sqlite3", clock=clock)


def runner(store, clock, notifier=None, **kwargs):
    return Runner(store, notifier or Recorder(), clock=clock, zone=ZONE, **kwargs)


def once(store, at, message="Stretch"):
    return store.add("Break", Action.NOTIFY, {"message": message}, Trigger.ONCE, {"at": at})


def test_due_filter_and_history_cutoff_preserve_order(store, clock, monkeypatch):
    monkeypatch.setattr("apps.backend.automation.store.MAX_RUNS", 2)
    jobs = [once(store, NOON + offset) for offset in (60, 90, 30)]
    assert store.active() == jobs
    assert store.active(due_by=NOON + 60) == [jobs[0], jobs[2]]
    clock.now += 90
    assert runner(store, clock).tick() == [(job.id, Outcome.DONE) for job in jobs]
    assert [entry.job_id for entry in store.runs()] == [jobs[2].id, jobs[1].id]


# Schedule arithmetic ---------------------------------------------------------------


def test_clock_and_trigger_validation():
    assert parse_clock("07:05").minute == 5
    for bad in ("7:05", "24:00", "07:60", 705, None, "07:05 "):
        with pytest.raises(Unsupported):
            parse_clock(bad)
    assert validate("once", {"at": NOON + 60}, NOON) == (Trigger.ONCE, {"at": NOON + 60})
    assert validate("interval", {"minutes": 5}, NOON)[1] == {"minutes": 5}
    assert validate("daily", {"time": "09:30"}, NOON)[1] == {"time": "09:30"}
    for kind, arguments in (
        ("once", {"at": NOON}),
        ("once", {"at": NOON + 367 * 86400}),
        ("once", {"at": float(NOON + 60)}),
        ("once", {"at": True}),
        ("interval", {"minutes": 4}),
        ("interval", {"minutes": 7 * 24 * 60 + 1}),
        ("interval", {"minutes": 5, "extra": 1}),
        ("daily", {"time": "9:30"}),
        ("file_changed", {"path": "a.txt"}),
        ("hourly", {}),
        ("once", []),
    ):
        with pytest.raises(Unsupported):
            validate(kind, arguments, NOON)


def test_due_times_coalesce_and_follow_local_days():
    assert first_due(Trigger.INTERVAL, {"minutes": 10}, NOON) == NOON + 600
    assert first_due(Trigger.DAILY, {"time": "13:00"}, NOON, ZONE) == NOON + 3600
    assert first_due(Trigger.DAILY, {"time": "11:00"}, NOON, ZONE) == NOON + 23 * 3600
    # Missing many intervals produces one run and the next slot in the future.
    assert next_due(Trigger.INTERVAL, {"minutes": 10}, NOON, NOON + 3605) == NOON + 4200
    assert next_due(Trigger.DAILY, {"time": "12:00"}, NOON, NOON + 3 * 86400, ZONE) == (
        NOON + 4 * 86400
    )
    assert next_due(Trigger.ONCE, {"at": NOON}, NOON, NOON) is None


def test_quiet_windows_wrap_midnight():
    late = int(datetime(2026, 12, 18, 23, 30, tzinfo=ZONE).timestamp())
    early = int(datetime(2026, 12, 18, 6, 59, tzinfo=ZONE).timestamp())
    seven = int(datetime(2026, 12, 18, 7, 0, tzinfo=ZONE).timestamp())
    assert quiet(late, ("22:00", "07:00"), ZONE)
    assert quiet(early, ("22:00", "07:00"), ZONE)
    assert not quiet(seven, ("22:00", "07:00"), ZONE)
    assert quiet(NOON, ("11:00", "13:00"), ZONE)
    assert not quiet(NOON, ("13:00", "14:00"), ZONE)
    assert not quiet(NOON, None, ZONE)


# Actions --------------------------------------------------------------------------


def test_action_validation(tmp_path):
    assert validate_name("  Morning   check ") == "Morning check"
    for bad in ("", "x" * 61, "bad\x00name", 3):
        with pytest.raises(Unsupported):
            validate_name(bad)
    assert validate_action("notify", {"message": " Drink  water "})[1] == {"message": "Drink water"}
    for arguments in (
        {"message": "password: hunter2"},
        {"message": "x" * 201},
        {"message": ""},
        {"message": "hi", "extra": 1},
        {},
    ):
        with pytest.raises(Unsupported):
            validate_action("notify", arguments)
    with pytest.raises(Unsupported):
        validate_action("write_file", {})
    _, arguments = validate_action("search_count", {"workspace": str(tmp_path), "query": "x"})
    assert arguments["workspace"] == str(tmp_path.resolve())
    with pytest.raises(OutOfScope):
        validate_action("search_count", {"workspace": None, "query": "x"})
    with pytest.raises(OutOfScope):
        validate_action("search_count", {"workspace": str(tmp_path / "missing"), "query": "x"})
    with pytest.raises(OutOfScope):
        validate_file_trigger({"workspace": str(tmp_path), "path": "..\\outside.txt"})


def test_search_count_reads_only(tmp_path):
    (tmp_path / "a.py").write_text("TODO one\nTODO two\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("todo three\n", encoding="utf-8")
    _, arguments = validate_action("search_count", {"workspace": str(tmp_path), "query": "todo"})
    before = sorted(path.name for path in tmp_path.rglob("*") if path.is_file())
    notice = execute("Todos", Action.SEARCH_COUNT, arguments, lambda: None)
    assert notice.text.startswith("3 matches in 2 files for 'todo'")
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == before


# Store and runs -------------------------------------------------------------------


def test_once_job_runs_exactly_once_across_restart(tmp_path, clock):
    path = tmp_path / "automation.sqlite3"
    job = once(JobStore(path, clock=clock), NOON + 30)
    notifier = Recorder()
    assert runner(JobStore(path, clock=clock), clock, notifier).tick() == []
    clock.now += 31
    # A fresh store and runner after a restart see the same due job and run it once.
    assert runner(JobStore(path, clock=clock), clock, notifier).tick() == [(job.id, Outcome.DONE)]
    for _ in range(3):
        assert runner(JobStore(path, clock=clock), clock, notifier).tick() == []
    assert [notice.text for notice in notifier.notices] == ["Stretch"]
    reopened = JobStore(path, clock=clock)
    assert reopened.get(job.id).state is State.FINISHED
    assert [run.outcome for run in reopened.runs()] == [Outcome.DONE]


def test_a_claim_cut_short_is_interrupted_not_repeated(store, clock):
    job = once(store, NOON + 10)
    clock.now += 11
    assert store.claim(store.get(job.id), NOON + 10, None, True) is not None
    # The process died before dispatch. The next start marks the claim and never reruns it.
    assert store.interrupt_stale() == 1
    notifier = Recorder()
    assert runner(store, clock, notifier).tick() == []
    assert notifier.notices == []
    assert store.runs()[0].outcome is Outcome.INTERRUPTED


def test_an_occurrence_cannot_be_claimed_twice(store, clock):
    job = store.add("Tick", Action.NOTIFY, {"message": "Tick"}, Trigger.INTERVAL, {"minutes": 5})
    clock.now += 300
    current = store.get(job.id)
    assert store.claim(current, current.next_due, current.next_due + 300, False) is not None
    assert store.claim(current, current.next_due, current.next_due + 300, False) is None
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE automation_job SET next_due = ? WHERE id = ?", (NOON + 300, job.id))
    assert store.claim(store.get(job.id), NOON + 300, NOON + 600, False) is None


def test_global_pause_holds_jobs_and_resume_runs_a_missed_one_once(store, clock):
    job = store.add("Tick", Action.NOTIFY, {"message": "Tick"}, Trigger.INTERVAL, {"minutes": 5})
    notifier = Recorder()
    work = runner(store, clock, notifier)
    store.set_paused(True)
    clock.now += 3600
    assert work.tick() == []
    store.set_paused(False)
    assert work.tick() == [(job.id, Outcome.DONE)]
    assert work.tick() == []
    assert len(notifier.notices) == 1
    assert "(due " in notifier.notices[0].text
    assert store.get(job.id).next_due == NOON + 3900


def test_quiet_hours_defer_until_the_window_ends(store, clock):
    job = once(store, NOON + 60)
    store.set_quiet(("12:00", "13:00"))
    notifier = Recorder()
    work = runner(store, clock, notifier)
    clock.now += 120
    assert work.tick() == []
    assert store.runs() == []
    clock.now = NOON + 3600
    assert work.tick() == [(job.id, Outcome.DONE)]
    assert len(notifier.notices) == 1
    with pytest.raises(Unsupported):
        store.set_quiet(("09:00", "09:00"))
    with pytest.raises(Unsupported):
        store.set_quiet(("9", "10:00"))


def test_paused_and_cancelled_jobs_do_not_run(store, clock):
    paused = once(store, NOON + 10)
    cancelled = once(store, NOON + 10, "Other")
    assert store.pause(paused.id) and store.cancel(cancelled.id)
    assert not store.pause(cancelled.id) and not store.resume(cancelled.id)
    clock.now += 20
    notifier = Recorder()
    work = runner(store, clock, notifier)
    assert work.tick() == []
    assert store.resume(paused.id)
    assert work.tick() == [(paused.id, Outcome.DONE)]
    assert store.get(cancelled.id).granted is None
    assert [notice.text for notice in notifier.notices] == ["Stretch"]


def test_revoked_permission_is_recorded_as_denied_and_can_be_restored(store, clock):
    job = store.add("Tick", Action.NOTIFY, {"message": "Tick"}, Trigger.INTERVAL, {"minutes": 5})
    assert store.revoke(job.id) and not store.revoke(job.id)
    notifier = Recorder()
    work = runner(store, clock, notifier)
    clock.now += 300
    assert work.tick() == [(job.id, Outcome.DENIED)]
    assert work.tick() == []
    assert notifier.notices == []
    assert store.regrant(store.get(job.id))
    clock.now += 300
    assert work.tick() == [(job.id, Outcome.DONE)]


def test_a_job_changed_outside_review_is_denied(store, clock):
    job = once(store, NOON + 10)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute(
            "UPDATE automation_job SET arguments = ? WHERE id = ?",
            ('{"message":"Something else"}', job.id),
        )
    clock.now += 20
    notifier = Recorder()
    assert runner(store, clock, notifier).tick() == [(job.id, Outcome.DENIED)]
    assert notifier.notices == []
    assert store.get(job.id).state is State.FINISHED


@pytest.mark.parametrize(
    ("change", "outcome"),
    [
        ("cancel", Outcome.CANCELLED),
        ("pause_job", Outcome.CANCELLED),
        ("pause_all", Outcome.CANCELLED),
        ("stop", Outcome.CANCELLED),
        ("revoke", Outcome.DENIED),
    ],
)
def test_changes_after_claim_stop_the_notice(store, clock, monkeypatch, change, outcome):
    job = store.add("Tick", Action.NOTIFY, {"message": "Tick"}, Trigger.INTERVAL, {"minutes": 5})
    clock.now += 300
    work = runner(store, clock)
    effects = {
        "cancel": lambda: store.cancel(job.id),
        "pause_job": lambda: store.pause(job.id),
        "pause_all": lambda: store.set_paused(True),
        "stop": work.stop.set,
        "revoke": lambda: store.revoke(job.id),
    }

    def racing_execute(name, action, arguments, check, note=""):
        effects[change]()
        return Notice(name, arguments["message"])

    monkeypatch.setattr("apps.backend.automation.runner.execute", racing_execute)
    assert work.tick() == [(job.id, outcome)]
    assert work.notifier.notices == []
    assert store.runs()[0].outcome is outcome


def test_stop_and_budget_bound_a_tick(store, clock):
    jobs = [once(store, NOON + 10, f"Job {index}") for index in range(4)]
    clock.now += 20
    stop = Event()
    stop.set()
    assert runner(store, clock, stop=stop).tick() == []
    store.request_stop()
    assert runner(store, clock).tick() == []
    store.request_stop(False)
    assert len(runner(store, clock, budget=2).tick()) == 2
    assert [job for job, _ in runner(store, clock).tick()] == [job.id for job in jobs[2:]]


def test_notifier_failure_is_recorded(store, clock):
    job = once(store, NOON + 10)
    clock.now += 20
    assert runner(store, clock, Recorder(fail=True)).tick() == [(job.id, Outcome.FAILED)]
    assert runner(store, clock).tick() == []


def test_job_limit(store):
    for index in range(MAX_JOBS):
        once(store, NOON + 10 + index)
    with pytest.raises(Unsupported):
        once(store, NOON + 999)


def test_file_trigger_runs_on_change_with_cooldown(tmp_path, store, clock):
    folder = tmp_path / "project"
    folder.mkdir()
    watched = folder / "notes.txt"
    watched.write_text("one", encoding="utf-8")
    from apps.backend.automation.actions import fingerprint

    targs = validate_file_trigger({"workspace": str(folder), "path": "notes.txt"})
    job = store.add(
        "Notes",
        Action.NOTIFY,
        {"message": "Notes changed"},
        Trigger.FILE,
        targs,
        fingerprint=fingerprint(targs),
    )
    notifier = Recorder()
    work = runner(store, clock, notifier)
    assert work.tick() == []
    watched.write_text("two", encoding="utf-8")
    assert work.tick() == [(job.id, Outcome.DONE)]
    watched.write_text("three", encoding="utf-8")
    clock.now += COOLDOWN - 1
    assert work.tick() == []
    clock.now += 1
    assert work.tick() == [(job.id, Outcome.DONE)]
    assert work.tick() == []
    watched.unlink()
    clock.now += COOLDOWN
    assert work.tick() == [(job.id, Outcome.DONE)]
    # A workspace that disappears is denied rather than read elsewhere.
    for child in folder.rglob("*"):
        if child.is_file():
            child.unlink()
    for child in sorted(folder.rglob("*"), reverse=True):
        child.rmdir()
    folder.rmdir()
    clock.now += COOLDOWN
    assert work.tick() == [(job.id, Outcome.DENIED)]
    assert len(notifier.notices) == 3


def test_single_instance_lock(tmp_path):
    lock = tmp_path / "automation.lock"
    with single_instance(lock), pytest.raises(AlreadyRunning), single_instance(lock):
        pass
    with single_instance(lock):
        pass


def test_serve_once_interrupts_stale_claims(store, clock, tmp_path):
    job = once(store, NOON + 10)
    clock.now += 20
    store.claim(store.get(job.id), NOON + 10, None, True)
    store.request_stop()
    runner(store, clock).serve(0.2, tmp_path / "automation.lock", once=True)
    assert store.runs()[0].outcome is Outcome.INTERRUPTED
    assert not store.controls().stop_requested


def test_logs_carry_events_not_content(store, clock, caplog):
    once(store, NOON + 10, "Secret plan for Friday")
    clock.now += 20
    with caplog.at_level(logging.INFO, logger="jarvis"):
        runner(store, clock).tick()
    assert "automation_run_done" in caplog.messages
    assert "Secret plan" not in caplog.text and "Break" not in caplog.text


def test_grant_digest_covers_the_whole_job():
    base = ("Name", Action.NOTIFY, {"message": "a"}, Trigger.ONCE, {"at": 1})
    digest = grant_digest(*base)
    assert grant_digest("Other", *base[1:]) != digest
    assert grant_digest(*base[:2], {"message": "b"}, *base[3:]) != digest
    assert grant_digest(*base[:4], {"at": 2}) != digest


# CLI -------------------------------------------------------------------------------


def _cli(tmp_path, *arguments, approve=lambda review: True, notifier=None):
    return cli.run(
        ["--database", str(tmp_path / "a.sqlite3"), "--lock", str(tmp_path / "a.lock"), *arguments],
        approve=approve,
        notifier=notifier,
    )


def test_cli_add_requires_approval(tmp_path, capsys, monkeypatch):
    reviews = []
    assert (
        _cli(
            tmp_path,
            "add",
            "Water",
            "--notify",
            "Drink water",
            "--every",
            "30",
            approve=lambda review: reviews.append(review) or False,
        )
        == 4
    )
    assert reviews[0].summary == "Water: show reminder 'Drink water'"
    assert "every 30 minutes" in reviews[0].preview
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert (
        _cli(
            tmp_path,
            "add",
            "Water",
            "--notify",
            "Drink water",
            "--every",
            "30",
            approve=cli.terminal_approval,
        )
        == 4
    )
    assert _cli(tmp_path, "list") == 0
    assert "No jobs are scheduled." in capsys.readouterr().out
    assert _cli(tmp_path, "add", "Water", "--notify", "Drink water", "--every", "30") == 0
    assert "#1 [active, allowed] Water" in capsys.readouterr().out


def test_cli_validation_errors(tmp_path, capsys):
    assert _cli(tmp_path, "add", "K", "--notify", "api key: abc", "--daily", "08:00") == 2
    assert _cli(tmp_path, "add", "K", "--notify", "x", "--at", "tomorrow") == 2
    assert _cli(tmp_path, "add", "K", "--notify", "x", "--at", "2000-01-01 08:00") == 2
    assert _cli(tmp_path, "add", "K", "--search", "x", "--daily", "08:00") == 3
    assert _cli(tmp_path, "add", "K", "--notify", "x", "--on-change", "a.txt") == 3
    assert _cli(tmp_path, "quiet", "22:00") == 2
    assert _cli(tmp_path, "cancel", "9") == 2
    assert _cli(tmp_path, "run", "--tick", "0.01") == 2


def test_cli_controls_and_run_once(tmp_path, capsys):
    at = (datetime.now(UTC) + timedelta(minutes=5)).astimezone().strftime("%Y-%m-%d %H:%M")
    assert _cli(tmp_path, "add", "Later", "--notify", "Later", "--at", at) == 0
    assert _cli(tmp_path, "add", "Tick", "--notify", "Tick", "--every", "5") == 0
    assert _cli(tmp_path, "pause", "2") == 0 and _cli(tmp_path, "resume", "2") == 0
    assert _cli(tmp_path, "revoke", "2") == 0
    assert _cli(tmp_path, "grant", "2", approve=lambda review: False) == 4
    assert _cli(tmp_path, "grant", "2") == 0
    assert _cli(tmp_path, "grant", "2") == 0
    assert _cli(tmp_path, "pause") == 0
    assert _cli(tmp_path, "quiet", "22:00", "07:00") == 0
    assert _cli(tmp_path, "status") == 0
    assert "Paused | quiet hours 22:00 to 07:00 | 2 active, 0 paused" in capsys.readouterr().out
    assert _cli(tmp_path, "resume") == 0 and _cli(tmp_path, "quiet", "off") == 0
    assert _cli(tmp_path, "cancel", "1") == 0
    notifier = Recorder()
    assert _cli(tmp_path, "run", "--once", notifier=notifier) == 0
    assert notifier.notices == []
    assert _cli(tmp_path, "stop") == 0
    assert JobStore(tmp_path / "a.sqlite3").controls().stop_requested
    with single_instance(tmp_path / "a.lock"):
        assert _cli(tmp_path, "run", "--once") == 5
    assert _cli(tmp_path, "list", "--all") == 0
    assert "#1 [cancelled, permission revoked] Later" in capsys.readouterr().out
