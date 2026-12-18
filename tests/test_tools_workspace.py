"""Offline workspace and approval tests. Temporary folders only."""

import logging
import os
import sys
from pathlib import Path

import pytest

from apps.backend.control.gate import Denied
from apps.backend.tools.policy import Declined, OutOfScope, ToolGate, Unsupported
from apps.backend.tools.workspace import STATE, Workspace


def yes(review):
    return True


def no(review):
    return False


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "notes.txt").write_bytes(b"alpha\n")
    (root / "docs").mkdir()
    return Workspace(root)


def test_broad_or_missing_roots_are_refused(tmp_path):
    for root in (Path(Path.home().anchor), Path.home(), Path.home().parent, tmp_path / "missing"):
        with pytest.raises(OutOfScope):
            Workspace(root)
    if os.environ.get("SystemRoot"):
        with pytest.raises(OutOfScope):
            Workspace(Path(os.environ["SystemRoot"]) / "System32")
    file = tmp_path / "file.txt"
    file.write_text("x")
    with pytest.raises(OutOfScope):
        Workspace(file)


@pytest.mark.parametrize(
    "path",
    [
        "..\\outside.txt",
        "../outside.txt",
        "docs/../../outside.txt",
        "/notes.txt",
        "\\notes.txt",
        "C:\\Windows\\win.ini",
        "C:notes.txt",
        "\\\\server\\share\\x.txt",
        "notes.txt:hidden",
        "CON",
        "nul.txt",
        "docs/COM1.log",
        "notes.txt.",
        "notes.txt ",
        "a?b",
        f"{STATE}/journal.jsonl",
        ".Jarvis-Tools/undo",
        "",
        "x" * 300,
        "tab\tname",
    ],
)
def test_paths_outside_the_workspace_are_refused(space, path):
    with pytest.raises(OutOfScope):
        space.read_bytes(path)
    with pytest.raises(OutOfScope):
        space.write(path, b"x", yes)


def test_git_internals_cannot_be_written(space):
    (space.root / ".git" / "hooks").mkdir(parents=True)
    with pytest.raises(OutOfScope):
        space.write(".git/hooks/pre-commit", b"#!/bin/sh\n", yes)
    with pytest.raises(OutOfScope):
        space.write(".GIT/config", b"[core]\n", yes)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
def test_junctions_and_hard_links_are_not_followed(space, tmp_path):
    import _winapi

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside", encoding="utf-8")
    _winapi.CreateJunction(str(outside), str(space.root / "linked"))
    with pytest.raises(OutOfScope):
        space.read_text("linked/secret.txt")
    with pytest.raises(OutOfScope):
        space.write("linked/new.txt", b"x", yes)
    assert not (outside / "new.txt").exists()
    kinds = {entry.name: entry.kind for entry in space.list()}
    assert kinds["linked"] == "link (not followed)" and STATE not in kinds
    assert "linked/secret.txt" not in space.walk()

    os.link(outside / "secret.txt", space.root / "alias.txt")
    with pytest.raises(OutOfScope):
        space.read_text("alias.txt")
    with pytest.raises(OutOfScope):
        space.write("alias.txt", b"changed", yes)
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "outside"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows short names")
def test_short_name_aliases_are_refused(space):
    import ctypes

    folder = space.root / "LongFolderNameForAlias"
    folder.mkdir()
    (folder / "file.txt").write_text("x")
    buffer = ctypes.create_unicode_buffer(512)
    ctypes.windll.kernel32.GetShortPathNameW(str(folder), buffer, 512)
    short = Path(buffer.value).name
    if not short or short == folder.name:
        pytest.skip("8.3 names are disabled on this volume")
    with pytest.raises(OutOfScope):
        space.read_text(f"{short}/file.txt")


def test_write_overwrite_delete_and_undo_are_reversible(space):
    created = space.write("docs/new.txt", b"first", yes)
    assert (space.root / "docs/new.txt").read_bytes() == b"first"
    assert created.before is None and created.path == "docs/new.txt"

    replaced = space.write("notes.txt", b"beta\n", yes)
    deleted = space.delete("docs/new.txt", yes)
    assert not (space.root / "docs/new.txt").exists()

    space.undo(deleted.id, yes)
    assert (space.root / "docs/new.txt").read_bytes() == b"first"
    space.undo(replaced.id, yes)
    assert (space.root / "notes.txt").read_text(encoding="utf-8") == "alpha\n"
    space.undo(created.id, yes)
    assert not (space.root / "docs/new.txt").exists()

    with pytest.raises(Unsupported):
        space.undo(created.id, yes)
    history = space.history()
    assert [change.operation for change in history][:3] == ["undo", "undo", "undo"]
    assert history[0].reverses == created.id
    with pytest.raises(Unsupported):
        space.undo(history[0].id, yes)
    with pytest.raises(Unsupported):
        space.undo("../../etc", yes)


def test_undo_never_overwrites_later_edits(space):
    change = space.write("notes.txt", b"beta\n", yes)
    (space.root / "notes.txt").write_text("edited by hand\n", encoding="utf-8")
    with pytest.raises(Unsupported):
        space.undo(change.id, yes)
    assert (space.root / "notes.txt").read_text(encoding="utf-8") == "edited by hand\n"


def test_declined_and_failing_approvals_change_nothing(space, caplog):
    def broken(review):
        raise RuntimeError("approver crashed")

    with caplog.at_level(logging.INFO, logger="jarvis"):
        for approver in (no, broken, lambda review: "yes"):
            with pytest.raises(Declined):
                space.write("notes.txt", b"beta\n", approver)
            with pytest.raises(Declined):
                space.delete("notes.txt", approver)
    assert (space.root / "notes.txt").read_text(encoding="utf-8") == "alpha\n"
    assert space.history() == []
    assert {record.msg for record in caplog.records} == {"tool_declined"}
    assert all("notes" not in str(record.args) for record in caplog.records)


def test_review_shows_scope_and_binds_to_unchanged_target(space):
    seen = []

    def change_during_review(review):
        seen.append(review)
        (space.root / "notes.txt").write_text("changed during review\n", encoding="utf-8")
        return True

    with pytest.raises(Denied):
        space.write("notes.txt", b"beta\n", change_during_review)
    assert (space.root / "notes.txt").read_text(encoding="utf-8") == "changed during review\n"
    assert "Replace notes.txt with 5 bytes" in seen[0].summary
    assert len(seen[0].digest) == 64 and "beta" not in repr(seen[0])

    def create_during_review(review):
        (space.root / "docs/late.txt").write_text("someone else", encoding="utf-8")
        return True

    with pytest.raises(Denied):
        space.write("docs/late.txt", b"mine", create_during_review)
    assert (space.root / "docs/late.txt").read_text(encoding="utf-8") == "someone else"


def test_expired_reviews_and_the_stop_latch_deny(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    now = [100.0]
    gate = ToolGate(clock=lambda: now[0])
    space = Workspace(root, gate)

    def slow(review):
        now[0] += 31
        return True

    with pytest.raises(Denied):
        space.write("a.txt", b"x", slow)
    assert not (root / "a.txt").exists()

    def stop(review):
        gate.stopped.set()
        return True

    with pytest.raises(Denied):
        space.write("a.txt", b"x", stop)
    with pytest.raises(Denied):
        space.write("a.txt", b"x", yes)
    assert not (root / "a.txt").exists()


def test_reads_lists_and_limits(space, monkeypatch):
    assert space.read_text("notes.txt") == "alpha\n"
    (space.root / "image.bin").write_bytes(b"\x89PNG\x00\x01")
    with pytest.raises(Unsupported):
        space.read_text("image.bin")
    with pytest.raises(OutOfScope):
        space.read_text("docs")
    with pytest.raises(OutOfScope):
        space.read_text("missing.txt")
    with pytest.raises(Unsupported):
        space.write("notes.txt", b"alpha\n", yes)
    with pytest.raises(Unsupported):
        space.write("big.bin", "not bytes", yes)
    names = [entry.name for entry in space.list(".")]
    assert names[0] == "docs" and "notes.txt" in names and STATE not in names
    assert space.walk() == ["image.bin", "notes.txt"]
    assert (space.root / STATE / ".gitignore").read_text() == "*\n"
    from apps.backend.tools import workspace as module

    monkeypatch.setattr(module, "MAX_FILE", 4)
    with pytest.raises(Unsupported):
        space.read_bytes("notes.txt")
