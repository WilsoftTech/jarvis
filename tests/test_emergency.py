"""The shared emergency stop and every headless process that must honor it."""

import asyncio
import secrets
import sys
import time
from threading import Event
from types import MappingProxyType

import pytest

from apps.backend import emergency
from apps.backend.automation import __main__ as automation_cli
from apps.backend.automation.actions import Action, Notice
from apps.backend.automation.runner import Runner
from apps.backend.automation.schedule import Trigger
from apps.backend.automation.store import JobStore, Outcome
from apps.backend.control.gate import Denied
from apps.backend.memory import __main__ as memory_cli
from apps.backend.tools import __main__ as tools_cli
from apps.backend.tools.policy import Operation, ToolGate


def wait_for(condition, seconds: float = 2.0) -> float:
    start = time.monotonic()
    while not condition():
        assert time.monotonic() - start < seconds, "timed out"
        time.sleep(0.005)
    return time.monotonic() - start


# The flag ----------------------------------------------------------------------------


def test_trigger_status_and_clear(emergency_flag):
    assert not emergency.active()
    assert emergency.trigger() and emergency.active()
    assert emergency.trigger()  # Idempotent.
    with pytest.raises(emergency.EmergencyActive):
        emergency.require_clear()
    assert emergency.clear() and not emergency.active()
    assert not emergency.clear()
    emergency.require_clear()


def test_any_entry_or_uninspectable_path_counts_as_stopped(emergency_flag, monkeypatch):
    emergency_flag.mkdir()
    assert emergency.active()
    emergency_flag.rmdir()

    def broken(_path):
        raise PermissionError

    monkeypatch.setattr(emergency.os, "lstat", broken)
    assert emergency.active()


def test_trigger_reports_when_it_cannot_record(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="ascii")
    assert not emergency.trigger(blocker / "data" / "emergency.stop")


# Linking a process ---------------------------------------------------------------------


def test_watcher_latches_the_local_stop_quickly_and_runs_cancellation_once():
    local, calls = Event(), []
    watch = emergency.SharedStop(local, on_stop=lambda: calls.append(1)).start()
    try:
        assert not local.is_set()
        emergency.trigger()
        assert wait_for(local.is_set) < 0.5
        time.sleep(0.15)
        assert calls == [1]
    finally:
        watch.close()


def test_a_local_stop_does_not_spread_but_emergency_does():
    local = Event()
    with emergency.SharedStop(local) as watch:
        local.set()
        time.sleep(0.12)
        assert not emergency.active()
        watch.emergency()
        assert emergency.active()


def test_starting_while_latched_refuses_and_sets_the_local_stop():
    emergency.trigger()
    local, calls = Event(), []
    with pytest.raises(emergency.EmergencyActive):
        emergency.SharedStop(local, on_stop=lambda: calls.append(1)).start()
    assert local.is_set() and calls == [1]


def test_a_failing_cancellation_hook_still_latches():
    local = Event()

    def broken():
        raise RuntimeError

    with emergency.SharedStop(local, on_stop=broken):
        emergency.trigger()
        wait_for(local.is_set)


def test_guarded_cancels_running_work():
    async def run():
        cancelled = asyncio.Event()

        async def work():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def stop_soon():
            await asyncio.sleep(0.1)
            emergency.trigger()

        stopper = asyncio.create_task(stop_soon())
        with pytest.raises(emergency.EmergencyActive):
            await emergency.guarded(work(), poll=0.01)
        await stopper
        assert cancelled.is_set()
        emergency.clear()
        assert await emergency.guarded(asyncio.sleep(0, result=7)) == 7

    asyncio.run(run())


def test_cli(monkeypatch, capsys):
    assert emergency.main(["status"]) == 0
    assert emergency.main(["stop"]) == 0 and emergency.active()
    assert emergency.main(["status"]) == emergency.EXIT_STOPPED
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert emergency.main(["clear"]) == emergency.EXIT_STOPPED and emergency.active()
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: "yes")
    assert emergency.main(["clear"]) == emergency.EXIT_STOPPED and emergency.active()
    monkeypatch.setattr("builtins.input", lambda _prompt: "CLEAR")
    assert emergency.main(["clear"]) == 0 and not emergency.active()
    assert emergency.main(["clear"]) == 0
    assert emergency.main([]) == 2 and emergency.main(["stop", "now"]) == 2


# Execution paths ------------------------------------------------------------------------


def test_tools_cli_refuses_and_stops_during_review(tmp_path, capsys):
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "a.txt").write_text("old", encoding="utf-8")
    base = ["--workspace", str(tmp_path / "w")]
    emergency.trigger()
    assert tools_cli.run([*base, "ls"]) == emergency.EXIT_STOPPED
    emergency.clear()

    def approve_then_stop(_review):
        emergency.trigger()
        time.sleep(0.2)
        return True

    code = tools_cli.run(
        [*base, "replace", "a.txt", "--old", "old", "--new", "new"], approve=approve_then_stop
    )
    assert code == emergency.EXIT_STOPPED
    assert (tmp_path / "w" / "a.txt").read_text(encoding="utf-8") == "old"
    assert "emergency stop is latched" in capsys.readouterr().err


def test_tool_gate_denies_after_the_shared_stop():
    gate = ToolGate()
    with emergency.SharedStop(gate.stopped):
        emergency.trigger()
        wait_for(gate.stopped.is_set)
        with pytest.raises(Denied):
            gate.review(Operation.WRITE, {}, "x", "")


def test_connector_server_is_closed_by_the_shared_stop(monkeypatch):
    closed = []

    class Slow:
        def __init__(self, spec, gate):
            self.gate = gate

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def tools(self):
            return {}

        def call(self, *args, **kwargs):
            emergency.trigger()
            wait_for(lambda: closed)
            from apps.backend.tools.connectors import ConnectorError

            raise ConnectorError("The connector stopped")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(tools_cli, "Connector", Slow)
    monkeypatch.setattr(tools_cli, "load_registry", lambda _path: {"notes": _Spec()})
    code = tools_cli.run(["mcp-call", "notes", "t"])
    assert code == emergency.EXIT_STOPPED and closed == [True]


class _Spec:
    name = "notes"
    tools = MappingProxyType({"t": "none"})


def test_automation_runner_refuses_and_stops(tmp_path):
    store = JobStore(tmp_path / "a.sqlite3")
    args = ["--database", str(tmp_path / "a.sqlite3"), "--lock", str(tmp_path / "a.lock")]
    emergency.trigger()
    assert automation_cli.run([*args, "run", "--once"]) == emergency.EXIT_STOPPED
    emergency.clear()
    store.add("T", Action.NOTIFY, {"message": "T"}, Trigger.ONCE, {"at": int(time.time()) + 3600})
    clock = [time.time() + 3601]
    shown = []

    class Notifier:
        def show(self, notice: Notice) -> None:
            shown.append(notice)

    emergency.trigger()
    runner = Runner(store, Notifier(), clock=lambda: clock[0])
    assert runner.tick() == [] and runner.stop.is_set() and shown == []
    emergency.clear()
    runner = Runner(store, Notifier(), clock=lambda: clock[0])

    def stop_during(name, action, arguments, check, note=""):
        emergency.trigger()
        return Notice(name, arguments["message"])

    import apps.backend.automation.runner as runner_module

    original = runner_module.execute
    runner_module.execute = stop_during
    try:
        assert runner.tick() == [(1, Outcome.CANCELLED)]
    finally:
        runner_module.execute = original
    assert shown == []


def test_serving_runner_exits_when_another_process_stops(tmp_path):
    store = JobStore(tmp_path / "a.sqlite3")
    runner = Runner(store, None)
    emergency_timer = __import__("threading").Timer(0.3, emergency.trigger)
    emergency_timer.start()
    start = time.monotonic()
    runner.serve(5, tmp_path / "a.lock")
    assert time.monotonic() - start < 2 and runner.stop.is_set()


def test_memory_refuses_writes_but_allows_reads_and_forgetting(tmp_path, capsys):
    database = ["--database", str(tmp_path / "m.sqlite3"), "--no-semantic"]
    assert memory_cli.run([*database, "remember", "Use metric units"]) == 0
    emergency.trigger()
    assert memory_cli.run([*database, "remember", "Another"]) == emergency.EXIT_STOPPED
    assert memory_cli.run([*database, "index"]) == emergency.EXIT_STOPPED
    assert memory_cli.run([*database, "list"]) == 0
    assert memory_cli.run([*database, "forget", "1"]) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hotkey listener")
def test_hotkey_listener_refuses_to_start_while_latched():
    from apps.backend.control.windows import EmergencyStop

    emergency.trigger()
    stop = EmergencyStop()
    with pytest.raises(emergency.EmergencyActive):
        stop.start()
    assert stop.stopped.is_set()
    emergency.clear()
    assert not emergency.active()
    stop.emergency()
    assert emergency.active() and stop.stopped.is_set()


def test_api_refuses_and_cancels_generation():
    pytest.importorskip("fastapi", reason="Optional backend extra is absent")
    import httpx

    from apps.backend.core.config import Settings
    from apps.backend.main import create_app

    token = secrets.token_hex(32)
    auth = {"Authorization": f"Bearer {token}"}

    async def run():
        started, stopped = asyncio.Event(), asyncio.Event()

        class Stall:
            async def generate(self, prompt, *, reasoning=False):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        app = create_app(Settings(_env_file=None), token=token, provider=Stall())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost", headers=auth
        ) as client:
            task = asyncio.create_task(client.post("/api/v1/ask", json={"prompt": "synthetic"}))
            await asyncio.wait_for(started.wait(), 2)
            emergency.trigger()
            response = await asyncio.wait_for(task, 2)
            assert response.status_code == 503 and stopped.is_set()
            again = await client.post("/api/v1/ask", json={"prompt": "synthetic"})
            assert again.status_code == 503

    asyncio.run(run())


def test_chat_stops_an_in_flight_answer(monkeypatch, capsys):
    from apps.backend import chat

    class Stall:
        async def generate(self, prompt, *, reasoning=False):
            emergency.trigger()
            await asyncio.Event().wait()

    monkeypatch.setattr(chat, "Ollama", Stall)
    monkeypatch.setattr("builtins.input", lambda _prompt: "hello")
    asyncio.run(asyncio.wait_for(chat.chat(), 3))
    assert "emergency stop is latched" in capsys.readouterr().out
