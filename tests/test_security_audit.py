"""Phase 14 static audit across every execution path. These checks guard against regressions."""

import ast
import json
import logging
from pathlib import Path

import pytest

from apps.backend.agent.task import Outcome as TaskOutcome
from apps.backend.automation.store import Outcome
from apps.backend.core.logging import _APPLICATION, EventFormatter

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "apps" / "backend"
SOURCES = sorted(BACKEND.rglob("*.py"))
SECRET = "hunter2-synthetic-secret"
# The only computed event names, each drawn from an enum checked below.
COMPUTED = {"f'automation_run_{outcome.value}'", "outcome.value"}

# Every process that can start work, and the one place each checks the shared stop.
ENTRY_POINTS = [
    "control/windows.py",
    "control/__main__.py",
    "agent/__main__.py",
    "browser/__main__.py",
    "voice/__main__.py",
    "voice/pipe.py",
    "hands/pipe.py",
    "hands/__main__.py",
    "perception/__main__.py",
    "tools/__main__.py",
    "memory/__main__.py",
    "automation/runner.py",
    "automation/__main__.py",
    "api/ask.py",
    "chat.py",
]


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _log_calls(tree: ast.Module):
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "log"
            and node.func.attr in {"debug", "info", "warning", "error", "critical", "exception"}
        ):
            yield node


def test_every_log_event_is_a_literal_allowlisted_name():
    found = 0
    for path in SOURCES:
        for call in _log_calls(_tree(path)):
            found += 1
            where = f"{path.relative_to(ROOT)}:{call.lineno}"
            assert len(call.args) == 1 and not call.keywords, f"{where} passes extra data"
            (message,) = call.args
            if isinstance(message, ast.Constant):
                assert message.value in _APPLICATION, f"{where} logs an unlisted event"
                continue
            # Computed events name an outcome code from a fixed enum, never content.
            source = ast.unparse(message)
            assert source in COMPUTED, f"{where} logs a computed message"
    assert found > 20
    for outcome in Outcome:
        if outcome is not Outcome.CLAIMED and outcome is not Outcome.INTERRUPTED:
            assert f"automation_run_{outcome.value}" in _APPLICATION
    assert {outcome.value for outcome in TaskOutcome} <= _APPLICATION


def test_the_formatter_never_writes_message_text_arguments_or_tracebacks():
    formatter = EventFormatter()
    try:
        raise ValueError(SECRET)
    except ValueError as exc:
        error = (type(exc), exc, exc.__traceback__)
    for message, args in ((SECRET, ()), ("tool_applied %s", (SECRET,)), ("%s", (SECRET,))):
        record = logging.LogRecord("jarvis", logging.ERROR, __file__, 1, message, args, error)
        output = formatter.format(record)
        assert SECRET not in output
        assert set(json.loads(output)) == {"time", "level", "event"}


def test_no_shell_execution_or_dynamic_code():
    for path in SOURCES:
        for node in ast.walk(_tree(path)):
            where = f"{path.relative_to(ROOT)}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.keyword) and node.arg == "shell":
                assert isinstance(node.value, ast.Constant) and node.value.value is False, where
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "compile", "__import__"}, where
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert not (
                    isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os"
                    and node.func.attr in {"system", "popen", "startfile"}
                ), where


def test_child_processes_do_not_inherit_the_api_token():
    """Every spawn passes a filtered environment or runs from a process that removed it."""
    spawning = set()
    for path in SOURCES:
        for node in ast.walk(_tree(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and (node.func.value.id, node.func.attr)
                in {
                    ("subprocess", "Popen"),
                    ("subprocess", "run"),
                    ("asyncio", "create_subprocess_exec"),
                }
            ):
                spawning.add(path)
    assert spawning
    for path in spawning:
        text = path.read_text(encoding="utf-8")
        filtered = "env=" in text or 'pop("JARVIS_API_TOKEN"' in text
        assert filtered, f"{path.relative_to(ROOT)} spawns with the full environment"


@pytest.mark.parametrize("entry", ENTRY_POINTS)
def test_every_entry_point_honors_the_shared_stop(entry):
    assert "emergency" in (BACKEND / entry).read_text(encoding="utf-8")


def test_the_desktop_shell_honors_the_shared_stop():
    shell = (ROOT / "apps/desktop/src-tauri/src/shell.rs").read_text(encoding="utf-8")
    assert '"emergency.stop"' in shell and "emergency_active()" in shell
    assert "fn halt" in shell and "trigger_emergency();" in shell
