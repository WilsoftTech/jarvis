"""Offline coding workflow tests. Git runs only in temporary repositories."""

import os
import shutil
import subprocess
import sys

import pytest

from apps.backend.tools import coding
from apps.backend.tools.policy import OutOfScope, Unsupported
from apps.backend.tools.workspace import Workspace

GIT = shutil.which("git")


def yes(review):
    yes.last = review
    return True


@pytest.fixture
def space(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_bytes(b'\xef\xbb\xbfGREETING = "hello"\r\nprint(GREETING)\r\n')
    (root / "README.md").write_bytes(b"Say hello\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "dep.js").write_bytes(b"hello")
    (root / "blob.bin").write_bytes(b"hello\x00\x01")
    return Workspace(root)


def test_search_is_literal_bounded_and_skips_noise(space):
    found = coding.search(space, "HELLO")
    assert [(match.path, match.line) for match in found] == [("README.md", 1), ("src/app.py", 1)]
    assert coding.search(space, "HELLO", ignore_case=False) == []
    assert coding.search(space, ".*") == []
    for query in ("", "x" * 201, "tab\there"):
        with pytest.raises(Unsupported):
            coding.search(space, query)


def test_replace_preserves_encoding_and_shows_a_diff(space):
    change = coding.replace(space, "src/app.py", 'GREETING = "hello"', 'GREETING = "hi"', yes)
    data = (space.root / "src/app.py").read_bytes()
    assert data == b'\xef\xbb\xbfGREETING = "hi"\r\nprint(GREETING)\r\n'
    assert '-GREETING = "hello"' in yes.last.preview and '+GREETING = "hi"' in yes.last.preview
    space.undo(change.id, yes)
    assert (space.root / "src/app.py").read_bytes().startswith(b'\xef\xbb\xbfGREETING = "hello"')
    with pytest.raises(Unsupported):
        coding.replace(space, "src/app.py", "GREETING", "X", yes)  # Appears twice.
    with pytest.raises(Unsupported):
        coding.replace(space, "src/app.py", "absent", "X", yes)
    with pytest.raises(Unsupported):
        coding.replace(space, "blob.bin", "hello", "X", yes)
    with pytest.raises(OutOfScope):
        coding.replace(space, "../outside.py", "a", "b", yes)


def _git(root, *arguments):
    subprocess.run(
        [GIT, "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
    )


@pytest.mark.skipif(GIT is None, reason="Git not installed")
def test_git_is_read_only_and_ignores_repository_commands(space, tmp_path):
    root = space.root
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "fixture@example.invalid")
    _git(root, "config", "user.name", "Fixture")
    _git(root, "add", "README.md", "src/app.py")
    _git(root, "commit", "-q", "-m", "Initial fixture")
    (root / "README.md").write_bytes(b"Say hi\n")
    status = coding.git(space, "status")
    assert " M README.md" in status and STATE_NAME not in status
    patch = coding.git(space, "diff")
    assert "-Say hello" in patch and "+Say hi" in patch
    assert "Initial fixture" in coding.git(space, "log")
    assert "README.md" in coding.git(space, "diff", "README.md")
    with pytest.raises(OutOfScope):
        coding.git(space, "diff", "../outside")
    with pytest.raises(Unsupported):
        coding.git(space, "push")

    # A repository-configured external diff runs under plain Git but not here.
    marker = tmp_path / "external-diff-ran"
    script = tmp_path / "external.py"
    script.write_text(f"open(r'{marker}', 'w').close()\n", encoding="utf-8")
    command = f'"{sys.executable}" "{script}"'.replace("\\", "/")
    _git(root, "config", "diff.external", command)
    subprocess.run([GIT, "-C", str(root), "diff"], capture_output=True, check=False)
    if not marker.exists():
        pytest.skip("Plain Git did not run the external diff on this system")
    marker.unlink()
    assert "+Say hi" in coding.git(space, "diff")
    assert not marker.exists()


STATE_NAME = ".jarvis-tools"


@pytest.mark.skipif(GIT is None, reason="Git not installed")
def test_git_refuses_missing_or_parent_repositories(tmp_path):
    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    _git(parent, "init", "-q")
    with pytest.raises(Unsupported):
        coding.git(Workspace(child), "status")
    (child / ".git").write_text("gitdir: ../elsewhere\n", encoding="utf-8")
    with pytest.raises(Unsupported):
        coding.git(Workspace(child), "status")
