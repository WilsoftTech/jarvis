"""Coding workflow inside a workspace: literal search, exact edits and read-only Git.

No shell, interpreter or build command is run. Edits go through the workspace gate with a
unified diff preview. Git runs with a fixed argument list. It cannot leave the workspace
repository, and fsmonitor, external diff drivers, text conversion and pagers are disabled.
Git still reads the repository's own configuration, so use only repositories you trust.
"""

import difflib
import os
import shutil
import subprocess
from dataclasses import dataclass

from .policy import Approver, OutOfScope, Unsupported
from .workspace import Change, Workspace

MAX_QUERY = 200
MAX_MATCHES = 200
MAX_SEARCH_FILE = 1024 * 1024
MAX_PREVIEW_LINES = 200
MAX_GIT_OUTPUT = 1024 * 1024
GIT_SECONDS = 20
SKIP = frozenset({".git", "node_modules", ".venv", "__pycache__", "target", "dist", "build"})


@dataclass(frozen=True)
class Match:
    path: str
    line: int
    text: str


def search(workspace: Workspace, query: str, *, ignore_case: bool = True) -> list[Match]:
    """Literal text search over UTF-8 files. Binary and large files are skipped."""
    if type(query) is not str or not 1 <= len(query) <= MAX_QUERY or not query.isprintable():
        raise Unsupported(f"Enter 1 to {MAX_QUERY} printable characters")
    needle = query.casefold() if ignore_case else query
    matches = []
    for name in workspace.walk(skip=SKIP):
        try:
            data = workspace.read_bytes(name)
        except (OutOfScope, Unsupported, OSError):
            continue
        if len(data) > MAX_SEARCH_FILE or b"\x00" in data[:8192]:
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if needle in (line.casefold() if ignore_case else line):
                matches.append(Match(name, number, line.strip()[:300]))
                if len(matches) >= MAX_MATCHES:
                    return matches
    return matches


def diff(name: str, before: str, after: str) -> str:
    lines = list(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            f"a/{name}",
            f"b/{name}",
        )
    )
    if len(lines) > MAX_PREVIEW_LINES:
        lines = [*lines[:MAX_PREVIEW_LINES], f"... {len(lines) - MAX_PREVIEW_LINES} more lines\n"]
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


def replace(workspace: Workspace, relative: str, old: str, new: str, approve: Approver) -> Change:
    """Replace text that occurs exactly once. Line endings and encoding are preserved."""
    if type(old) is not str or type(new) is not str or not old or old == new:
        raise Unsupported("Enter different old and new text")
    if len(old) > 20_000 or len(new) > 20_000 or "\x00" in old + new:
        raise Unsupported("Edits are limited to 20,000 characters")
    data = workspace.read_bytes(relative)
    bom = data.startswith(b"\xef\xbb\xbf")
    text = workspace.read_text(relative)
    crlf = "\r\n" in text
    normalized_old = old.replace("\r\n", "\n").replace("\n", "\r\n") if crlf else old
    normalized_new = new.replace("\r\n", "\n").replace("\n", "\r\n") if crlf else new
    if text.count(normalized_old) != 1:
        raise Unsupported("The old text must appear exactly once in the file")
    updated = text.replace(normalized_old, normalized_new)
    encoded = ("\ufeff" if bom else "").encode("utf-8") + updated.encode("utf-8")
    _, name = workspace.resolve(relative)
    return workspace.write(relative, encoded, approve, preview=diff(name, text, updated))


def _git() -> str:
    found = shutil.which("git")
    if not found:
        raise Unsupported("Git is not installed")
    return found


def git(workspace: Workspace, command: str, path: str | None = None) -> str:
    """Run `status`, `diff` or `log` read-only in the workspace repository."""
    repository = workspace.root / ".git"
    try:
        info = os.lstat(repository)
    except OSError:
        raise Unsupported("The workspace is not the root of a Git repository") from None
    if (
        not os.path.isdir(repository)
        or os.path.islink(repository)
        or (getattr(info, "st_file_attributes", 0) & 0x400)
    ):
        raise Unsupported("Linked repositories and worktrees are not supported")
    commands = {
        "status": ["status", "--porcelain=v1", "--branch", "--untracked-files=normal"],
        "diff": ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--stat", "--patch"],
        "log": ["log", "--no-color", "--max-count=20", "--format=%h %ad %s", "--date=short"],
    }
    if command not in commands:
        raise Unsupported("Use status, diff or log")
    arguments = commands[command]
    if path is not None:
        _, name = workspace.resolve(path, missing=True)
        arguments = [*arguments, "--", f":(literal){name}"]
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"SYSTEMROOT", "PATH", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE",
                           "HOMEPATH", "APPDATA", "LOCALAPPDATA"}
    }  # fmt: skip
    environment |= {
        "GIT_CEILING_DIRECTORIES": str(workspace.root.parent),
        "GIT_DIR": str(repository),
        "GIT_WORK_TREE": str(workspace.root),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_PAGER": "",
        "GIT_EXTERNAL_DIFF": "",
        "LC_ALL": "C",
    }
    try:
        completed = subprocess.run(
            [
                _git(),
                "-c", "core.fsmonitor=false",
                "-c", "core.pager=",
                "-c", "diff.external=",
                "-c", "core.hooksPath=NUL",
                "-c", "safe.directory=" + workspace.root.as_posix(),
                "--no-pager",
                *arguments,
            ],
            check=False,
            cwd=workspace.root,
            env=environment,
            capture_output=True,
            timeout=GIT_SECONDS,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise Unsupported("Git took too long") from None
    except OSError:
        raise Unsupported("Git could not start") from None
    if completed.returncode != 0:
        raise Unsupported("Git could not read this repository")
    output = completed.stdout[:MAX_GIT_OUTPUT].decode("utf-8", errors="replace")
    if len(completed.stdout) > MAX_GIT_OUTPUT:
        output += "\n... output truncated\n"
    return output
