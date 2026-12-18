"""Offline CLI tests. Approval is injected. The terminal prompt is tested separately."""

import json
import sys
from pathlib import Path

import pytest

from apps.backend.tools import __main__ as cli
from apps.backend.tools.policy import Operation, Review
from scripts import tool_fixtures

SERVER = Path(__file__).resolve().parents[1] / "scripts" / "mcp_fixture_server.py"


def yes(review):
    return True


def no(review):
    return False


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    (root / "budget.xlsx").write_bytes(tool_fixtures.workbook())
    (root / "report.docx").write_bytes(tool_fixtures.document())
    (root / "notes.txt").write_bytes(b"hello\n")
    return root


def call(folder, *arguments, approve=yes, registry=None):
    options = ["--workspace", str(folder)]
    if registry is not None:
        options += ["--registry", str(registry)]
    return cli.run([*options, *arguments], approve=approve)


def test_document_edits_and_undo_through_the_cli(folder, capsys):
    assert call(folder, "xlsx-set", "budget.xlsx", "B2", "1300", "--number") == 0
    change = capsys.readouterr().out.split("Change ")[1].strip(" .\n")
    assert call(folder, "xlsx-read", "budget.xlsx") == 0
    assert "B2\t1300.0" in capsys.readouterr().out
    assert call(folder, "docx-replace", "report.docx", "draft", "final") == 0
    assert call(folder, "docx-append", "report.docx", "Signed off") == 0
    assert call(folder, "docx-read", "report.docx") == 0
    output = capsys.readouterr().out
    assert "2\tStatus: final" in output and "4\tSigned off" in output
    assert call(folder, "undo", change) == 0
    assert call(folder, "history") == 0
    assert f"reverses {change}" in capsys.readouterr().out
    assert (folder / "budget.xlsx").read_bytes() == tool_fixtures.workbook()


def test_file_commands_and_exit_codes(folder, capsys):
    assert call(folder, "copy", "notes.txt", "copy.txt") == 0
    assert (folder / "copy.txt").read_bytes() == b"hello\n"
    assert call(folder, "delete", "copy.txt", approve=no) == 4
    assert "Declined. Nothing changed." in capsys.readouterr().err
    assert (folder / "copy.txt").exists()
    assert call(folder, "read", "../outside.txt") == 3
    assert "Denied:" in capsys.readouterr().err
    assert call(folder, "xlsx-set", "budget.xlsx", "B5", "1") == 2
    assert "Formula" in capsys.readouterr().err
    assert call(folder, "ls") == 0
    assert "budget.xlsx" in capsys.readouterr().out
    assert call(folder, "search", "hello") == 0
    assert "notes.txt:1: hello" in capsys.readouterr().out
    assert call(folder, "replace", "notes.txt", "--old", "hello", "--new", "hi") == 0
    assert (folder / "notes.txt").read_bytes() == b"hi\n"
    assert cli.run(["read", "notes.txt"], approve=yes) == 3


def test_connector_commands(folder, tmp_path, capsys):
    log = tmp_path / "log.jsonl"
    registry = tmp_path / "connectors.json"
    command = [sys.executable, "-I", "-B", str(SERVER), "--log", str(log)]
    registry.write_text(
        json.dumps(
            {
                "version": 1,
                "connectors": {
                    "fixture": {
                        "command": command,
                        "tools": {
                            "echo": {"receives": "none"},
                            "save_note": {"receives": "workspace_text"},
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    assert call(folder, "connectors", registry=registry) == 0
    assert "fixture: echo (none), save_note (workspace_text)" in capsys.readouterr().out
    assert call(folder, "mcp-tools", "fixture", registry=registry) == 0
    assert "delete_everything" not in capsys.readouterr().out
    assert call(folder, "mcp-call", "fixture", "delete_everything", registry=registry) == 3
    assert call(folder, "mcp-call", "other", "echo", registry=registry) == 3
    assert (
        call(folder, "mcp-call", "fixture", "echo", "--attach", "text=notes.txt", registry=registry)
        == 3
    )
    assert not log.exists()
    arguments = ["mcp-call", "fixture", "save_note", "--args", '{"title": "t"}']
    assert call(folder, *arguments, "--attach", "body=notes.txt", registry=registry) == 0
    assert "saved 6 characters" in capsys.readouterr().out
    assert json.loads(log.read_text(encoding="utf-8"))["arguments"]["body"] == "hello\n"
    assert call(folder, "connectors", registry=tmp_path / "none.json") == 0
    assert "No connectors are approved." in capsys.readouterr().out


def test_terminal_approval_needs_an_interactive_person(monkeypatch, capsys):
    review = Review(Operation.WRITE, "Replace notes.txt", "0" * 64, 0.0, "preview text")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert cli.terminal_approval(review) is False
    assert "interactive terminal" in capsys.readouterr().out

    class Terminal:
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Terminal())
    for answer, expected in (("APPLY", True), ("apply", False), ("yes", False), ("", False)):
        monkeypatch.setattr("builtins.input", lambda prompt, answer=answer: answer)
        assert cli.terminal_approval(review) is expected
    output = capsys.readouterr().out
    assert "Replace notes.txt" in output and "preview text" in output
