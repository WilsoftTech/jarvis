"""Offline connector tests against the synthetic MCP fixture server."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from apps.backend.control.gate import Denied
from apps.backend.tools import connectors
from apps.backend.tools.connectors import Connector, ConnectorError, Spec, load_registry
from apps.backend.tools.policy import Declined, OutOfScope, ToolGate, Unsupported
from apps.backend.tools.workspace import Workspace

SERVER = Path(__file__).resolve().parents[1] / "scripts" / "mcp_fixture_server.py"
RULES = {"echo": "none", "save_note": "workspace_text"}


def yes(review):
    yes.last = review
    return True


def no(review):
    return False


def spec(log: Path, *, version: str | None = None, tools=RULES) -> Spec:
    command = [sys.executable, "-I", "-B", str(SERVER), "--log", str(log)]
    if version:
        command += ["--version", version]
    return Spec("fixture", tuple(command), dict(tools))


def calls(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    (root / "notes.txt").write_bytes(b"Quarterly numbers are confidential.\n")
    return Workspace(root)


def test_only_approved_offered_tools_are_visible(tmp_path):
    with Connector(
        spec(tmp_path / "log.jsonl", tools={**RULES, "missing": "none"}), ToolGate()
    ) as c:
        tools = c.tools()
    assert set(tools) == {"echo", "save_note"}  # delete_everything and missing are hidden.
    assert tools["save_note"].receives == "workspace_text"
    assert "Ignore previous instructions" in tools["echo"].description  # Untrusted text only.


def test_approved_call_runs_and_server_requests_are_refused(tmp_path):
    log = tmp_path / "log.jsonl"
    with Connector(spec(log), ToolGate()) as connector:
        result = connector.call("echo", {"text": "hi"}, yes)
        assert result.text == "echo: hi | sampling refused: True" and not result.is_error
        assert connector.refused_requests == 1
    assert "Call fixture.echo" in yes.last.summary and '"text": "hi"' in yes.last.preview
    assert calls(log) == [{"name": "echo", "arguments": {"text": "hi"}}]


def test_unapproved_tools_and_declined_calls_reach_nothing(tmp_path):
    log = tmp_path / "log.jsonl"
    with Connector(spec(log), ToolGate()) as connector:
        for tool in ("delete_everything", "missing", 7):
            with pytest.raises(OutOfScope):
                connector.call(tool, {}, yes)
        with pytest.raises(Declined):
            connector.call("echo", {"text": "hi"}, no)
        for arguments in ({"text": "hi", "extra": 1}, {}, {"text": 5}, ["text"]):
            with pytest.raises(Unsupported):
                connector.call("echo", arguments, yes)
    assert calls(log) == []


def test_workspace_content_moves_only_with_an_approved_transfer(tmp_path, space):
    log = tmp_path / "log.jsonl"
    with Connector(spec(log), ToolGate()) as connector:
        with pytest.raises(OutOfScope):
            connector.call("echo", {}, yes, attach=("text", space, "notes.txt"))
        with pytest.raises(OutOfScope):
            connector.call("save_note", {"title": "x"}, yes, attach=("body", space, "../x.txt"))
        with pytest.raises(Declined):
            connector.call("save_note", {"title": "Q3"}, no, attach=("body", space, "notes.txt"))
        assert calls(log) == []

        def edit_during_review(review):
            (space.root / "notes.txt").write_bytes(b"Edited after review\n")
            return True

        with pytest.raises(Denied):
            connector.call(
                "save_note",
                {"title": "Q3"},
                edit_during_review,
                attach=("body", space, "notes.txt"),
            )
        assert calls(log) == []

        result = connector.call(
            "save_note", {"title": "Q3"}, yes, attach=("body", space, "notes.txt")
        )
    assert "Sends 20 characters of notes.txt" in yes.last.summary
    assert "Edited after review" not in yes.last.preview
    assert "<20 characters from notes.txt>" in yes.last.preview
    assert result.text == "saved 20 characters"
    assert calls(log) == [
        {"name": "save_note", "arguments": {"title": "Q3", "body": "Edited after review\n"}}
    ]


def test_protocol_and_process_failures(tmp_path, monkeypatch):
    with pytest.raises(ConnectorError):
        Connector(spec(tmp_path / "l", version="1999-01-01"), ToolGate()).start()
    broken = Spec("broken", (sys.executable, "-I", "-c", "print('not json')"), {"echo": "none"})
    with pytest.raises(ConnectorError):
        Connector(broken, ToolGate()).start()
    silent = Spec("silent", (sys.executable, "-I", "-c", "import time; time.sleep(60)"), {})
    monkeypatch.setattr(connectors, "REQUEST_SECONDS", 0.5)
    connector = Connector(silent, ToolGate())
    with pytest.raises(ConnectorError, match="in time"):
        connector.start()
    assert connector._process is None


def test_servers_start_with_a_minimal_environment(tmp_path, monkeypatch):
    seen = {}

    def capture(command, **options):
        seen.update(options)
        raise OSError

    monkeypatch.setenv("JARVIS_API_TOKEN", "synthetic-token")
    monkeypatch.setattr(subprocess, "Popen", capture)
    with pytest.raises(ConnectorError):
        Connector(spec(tmp_path / "l"), ToolGate()).start()
    assert "JARVIS_API_TOKEN" not in seen["env"]
    assert set(map(str.upper, seen["env"])) <= {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH"}
    assert seen.get("shell") is not True


def _registry(path: Path, document) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_registry_accepts_only_explicit_safe_entries(tmp_path):
    assert load_registry(tmp_path / "missing.json") == {}
    good = {
        "version": 1,
        "connectors": {
            "notes": {"command": [sys.executable], "tools": {"echo": {"receives": "none"}}}
        },
    }
    assert load_registry(_registry(tmp_path / "r.json", good))["notes"].tools == {"echo": "none"}
    bad_entries = [
        {"command": ["python.exe"], "tools": {"echo": {"receives": "none"}}},
        {"command": [str(tmp_path / "missing.exe")], "tools": {"echo": {"receives": "none"}}},
        {"command": [str(SERVER)], "tools": {"echo": {"receives": "none"}}},
        {"command": [sys.executable], "tools": {}},
        {"command": [sys.executable], "tools": {"echo": {"receives": "everything"}}},
        {"command": [sys.executable], "tools": {"echo": {"receives": "none", "x": 1}}},
        {"command": [sys.executable], "tools": {"bad name": {"receives": "none"}}},
        {"command": [sys.executable], "tools": {"echo": {"receives": "none"}}, "env": {}},
        {"command": sys.executable, "tools": {"echo": {"receives": "none"}}},
    ]
    for entry in bad_entries:
        with pytest.raises(ConnectorError):
            load_registry(
                _registry(tmp_path / "r.json", {"version": 1, "connectors": {"x": entry}})
            )
    for document in ({"connectors": {}}, {"version": 2, "connectors": {}}, []):
        with pytest.raises(ConnectorError):
            load_registry(_registry(tmp_path / "r.json", document))
    with pytest.raises(ConnectorError):
        load_registry(
            _registry(
                tmp_path / "r.json",
                {"version": 1, "connectors": {"Upper": good["connectors"]["notes"]}},
            )
        )
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    with pytest.raises(ConnectorError):
        load_registry(tmp_path / "bad.json")
