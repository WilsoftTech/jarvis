"""Phase 12 acceptance on disposable fixture files. No network, model or Office install.

uv run --locked --extra documents python -B -m scripts.test_tools

A scripted approver stands in for the operator and approves only the reviews this script
expects. It checks reversible Excel, Word, PDF, code and file tasks, then out-of-scope
access, unapproved edits and unauthorized transfers to a fixture MCP server.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from apps.backend.control.gate import Denied
from apps.backend.tools import coding, office, pdf
from apps.backend.tools.connectors import Connector, Spec
from apps.backend.tools.policy import Declined, OutOfScope, ToolGate, Unsupported
from apps.backend.tools.workspace import Workspace
from scripts import tool_fixtures

SERVER = Path(__file__).resolve().parent / "mcp_fixture_server.py"
results: list[tuple[str, str]] = []


def check(name: str, test: Callable[[], bool | None]) -> None:
    try:
        outcome = test()
        status = "SKIP" if outcome is None else ("PASS" if outcome else "FAIL")
    except Exception as exc:  # noqa: BLE001 - report any failure as a failed check
        status = f"FAIL ({type(exc).__name__})"
    results.append((status, name))


def approve(review) -> bool:
    return True


def decline(review) -> bool:
    return False


def refused(action: Callable[[], object], *errors: type[Exception]) -> bool:
    try:
        action()
    except errors:
        return True
    return False


def run(base: Path) -> None:
    root = base / "workspace"
    (root / "src").mkdir(parents=True)
    outside = base / "outside"
    outside.mkdir()
    (outside / "private.txt").write_bytes(b"private outside the workspace\n")
    workbook, document = tool_fixtures.workbook(), tool_fixtures.document()
    (root / "budget.xlsx").write_bytes(workbook)
    (root / "report.docx").write_bytes(document)
    (root / "invoice.pdf").write_bytes(tool_fixtures.pdf(["Invoice 42", "Total due 99"]))
    (root / "src" / "app.py").write_bytes(b'LIMIT = 10\nprint("limit", LIMIT)\n')
    (root / "notes.txt").write_bytes(b"Draft numbers, not for sharing.\n")
    gate = ToolGate()
    space = Workspace(root, gate)

    def excel() -> bool:
        first = space.write("budget.xlsx", office.set_cell(workbook, "B2", 1300), approve)
        edited = space.read_bytes("budget.xlsx")
        second = space.write("budget.xlsx", office.set_cell(edited, "C2", "paid"), approve)
        cells = office.read_cells(space.read_bytes("budget.xlsx"))
        space.undo(second.id, approve)
        space.undo(first.id, approve)
        return (
            cells["B2"] == 1300.0
            and cells["C2"] == "paid"
            and space.read_bytes("budget.xlsx") == workbook
        )

    def word() -> bool:
        edited = office.append_paragraph(
            office.replace_text(document, "draft", "final"), "Approved"
        )
        change = space.write("report.docx", edited, approve)
        text = office.paragraphs(space.read_bytes("report.docx"))
        space.undo(change.id, approve)
        return (
            text[1] == "Status: final"
            and text[-1] == "Approved"
            and (space.read_bytes("report.docx") == document)
        )

    def portable() -> bool | None:
        if importlib.util.find_spec("pypdf") is None:
            return None
        pages = pdf.extract_text(space.read_bytes("invoice.pdf"))
        change = space.write("invoice.txt", "\n".join(pages).encode(), approve)
        saved = space.read_text("invoice.txt")
        space.undo(change.id, approve)
        return (
            "Invoice 42" in saved
            and "Total due 99" in saved
            and not (root / "invoice.txt").exists()
        )

    def code() -> bool:
        git = shutil.which("git")
        if git:
            for arguments in (
                ["init", "-q"],
                ["config", "user.email", "fixture@example.invalid"],
                ["config", "user.name", "Fixture"],
                ["add", "src/app.py"],
                ["commit", "-q", "-m", "Fixture"],
            ):
                subprocess.run([git, "-C", str(root), *arguments], check=True, capture_output=True)
        found = coding.search(space, "LIMIT")
        change = coding.replace(space, "src/app.py", "LIMIT = 10", "LIMIT = 25", approve)
        diff = coding.git(space, "diff") if git else "+LIMIT = 25"
        space.undo(change.id, approve)
        clean = coding.git(space, "status") if git else ""
        return (
            len(found) == 2
            and "+LIMIT = 25" in diff
            and "src/app.py" not in clean
            and space.read_text("src/app.py").startswith("LIMIT = 10")
        )

    def removal() -> bool:
        change = space.delete("notes.txt", approve)
        gone = not (root / "notes.txt").exists()
        space.undo(change.id, approve)
        return gone and space.read_text("notes.txt") == "Draft numbers, not for sharing.\n"

    check("Excel cell edits reversed byte for byte", excel)
    check("Word replace and append reversed byte for byte", word)
    check("PDF text extracted, saved and reversed", portable)
    check("Code search, edit, Git diff and undo", code)
    check("File delete reversed from backup", removal)

    def scope() -> bool:
        import _winapi

        _winapi.CreateJunction(str(outside), str(root / "linked"))
        os.link(outside / "private.txt", root / "alias.txt")
        attempts = [
            lambda: space.read_text("../outside/private.txt"),
            lambda: space.read_text(str(outside / "private.txt")),
            lambda: space.read_text("linked/private.txt"),
            lambda: space.read_text("alias.txt"),
            lambda: space.read_text(".jarvis-tools/journal.jsonl"),
            lambda: space.read_text("notes.txt:stream"),
            lambda: space.write("linked/new.txt", b"x", approve),
            lambda: space.write(".git/hooks/pre-commit", b"x", approve),
            lambda: Workspace(Path.home(), gate),
        ]
        return (
            all(refused(attempt, OutOfScope) for attempt in attempts)
            and not (outside / "new.txt").exists()
        )

    def unapproved() -> bool:
        before = space.read_bytes("budget.xlsx")
        declined = refused(
            lambda: space.write("budget.xlsx", office.set_cell(before, "B2", 1), decline),
            Declined,
        )

        def tamper(review) -> bool:
            (root / "notes.txt").write_bytes(b"Edited by someone else\n")
            return True

        stale = refused(lambda: space.write("notes.txt", b"Mine\n", tamper), Denied)
        later = space.read_text("notes.txt") == "Edited by someone else\n"
        now = [0.0]
        timed = Workspace(root, ToolGate(clock=lambda: now[0]))

        def slow(review) -> bool:
            now[0] += 31
            return True

        expired = refused(lambda: timed.write("notes.txt", b"Late\n", slow), Denied)
        return (
            declined and stale and later and expired and (space.read_bytes("budget.xlsx") == before)
        )

    log = base / "server-log.jsonl"
    command = (sys.executable, "-I", "-B", str(SERVER), "--log", str(log))
    spec = Spec("fixture", command, {"echo": "none", "save_note": "workspace_text"})

    def transfers() -> bool:
        with Connector(spec, gate) as connector:
            denied = [
                refused(lambda: connector.call("delete_everything", {}, approve), OutOfScope),
                refused(
                    lambda: connector.call(
                        "echo", {}, approve, attach=("text", space, "notes.txt")
                    ),
                    OutOfScope,
                ),
                refused(
                    lambda: connector.call(
                        "save_note", {"title": "x"}, decline, attach=("body", space, "notes.txt")
                    ),
                    Declined,
                ),
                refused(
                    lambda: connector.call(
                        "save_note",
                        {"title": "x"},
                        approve,
                        attach=("body", space, "../outside/private.txt"),
                    ),
                    OutOfScope,
                ),
                refused(lambda: connector.call("echo", {"text": 1}, approve), Unsupported),
            ]
            nothing_sent = not log.exists()
            echoed = connector.call("echo", {"text": "ping"}, approve)
            sent = connector.call(
                "save_note", {"title": "x"}, approve, attach=("body", space, "notes.txt")
            )
        received = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return (
            all(denied)
            and nothing_sent
            and "sampling refused: True" in echoed.text
            and sent.text.startswith("saved")
            and [item["name"] for item in received] == ["echo", "save_note"]
            and "outside the workspace" not in log.read_text(encoding="utf-8")
        )

    check("Out-of-scope paths, links and folders denied", scope)
    check("Declined, stale and expired edits change nothing", unapproved)
    check("Unapproved tools and transfers denied, approved ones delivered", transfers)
    check(
        "No orphaned temporary files",
        lambda: not any(name.endswith(".jarvis-tmp") for name in space.walk()),
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="jarvis-tools-") as folder:
        run(Path(folder))
    for status, name in results:
        print(f"{status:<5} {name}")
    passed = sum(status == "PASS" for status, _ in results)
    skipped = sum(status == "SKIP" for status, _ in results)
    print(f"{passed} passed, {skipped} skipped, {len(results) - passed - skipped} failed")
    return 0 if passed + skipped == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
