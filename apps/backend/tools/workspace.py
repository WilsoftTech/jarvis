"""Scoped workspace files. Every change is approved once, journaled and reversible.

Paths are relative to one operator-chosen folder. Absolute, drive, UNC and device paths,
alternate data streams, parent references, links, junctions, hard-linked files and short
name aliases are refused. JARVIS keeps backups and a journal in `.jarvis-tools`, which
workspace operations cannot reach. Writes into `.git` are refused so a change cannot plant
hooks or configuration.
"""

import hashlib
import json
import os
import re
import stat
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path, PureWindowsPath

from .policy import Approver, Operation, OutOfScope, ToolGate, Unsupported

STATE = ".jarvis-tools"
MAX_FILE = 10 * 1024 * 1024
MAX_PATH = 260
MAX_ENTRIES = 500
MAX_JOURNAL = 10_000
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(\..*)?$")
_FORBIDDEN = set('<>"|?*')
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_ID = re.compile(r"[0-9a-f]{12}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Change:
    id: str
    operation: str
    path: str
    before: str | None
    after: str | None
    time: int
    reverses: str | None = None


@dataclass(frozen=True)
class Entry:
    name: str
    kind: str
    size: int | None


def _protected_roots() -> list[Path]:
    roots = []
    for name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(name)
        if value:
            try:
                roots.append(Path(value).resolve())
            except OSError:
                continue
    return roots


def _check_root(root: Path) -> None:
    home = Path.home().resolve()
    if root == Path(root.anchor) or home.is_relative_to(root):
        raise OutOfScope("Choose a project folder, not a drive, profile or its parent")
    for protected in _protected_roots():
        if root.is_relative_to(protected) or protected.is_relative_to(root):
            raise OutOfScope("System and program folders cannot be a workspace")


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE)


class Workspace:
    def __init__(
        self,
        root: Path | str,
        gate: ToolGate | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        try:
            candidate = Path(root)
            if _linked(os.lstat(candidate)):
                raise OutOfScope("The workspace folder cannot be a link")
            resolved = candidate.resolve(strict=True)
        except OSError:
            raise OutOfScope("The workspace folder does not exist") from None
        if not resolved.is_dir():
            raise OutOfScope("The workspace must be a folder")
        _check_root(resolved)
        self.root = resolved
        self.gate = gate if gate is not None else ToolGate()
        self.clock = clock
        self._state = resolved / STATE
        try:
            (self._state / "undo").mkdir(parents=True, exist_ok=True)
            if _linked(os.lstat(self._state)) or _linked(os.lstat(self._state / "undo")):
                raise OutOfScope("The workspace state folder cannot be a link")
            ignore = self._state / ".gitignore"
            if not ignore.exists():
                ignore.write_text("*\n", encoding="ascii")
        except OSError:
            raise OutOfScope("Cannot create workspace state") from None

    # Paths ---------------------------------------------------------------------------

    def resolve(
        self, relative: str, *, write: bool = False, missing: bool = False, folder: bool = False
    ) -> tuple[Path, str]:
        """Return an absolute path and its canonical relative name, or refuse."""
        if type(relative) is not str or not 1 <= len(relative) <= MAX_PATH:
            raise OutOfScope("Enter a relative path inside the workspace")
        if not relative.isprintable() or ":" in relative:
            raise OutOfScope("Drive letters and alternate streams are not allowed")
        pure = PureWindowsPath(relative)
        if pure.drive or pure.root:
            raise OutOfScope("Enter a path relative to the workspace")
        parts = [] if relative in (".", "./", ".\\") and folder else list(pure.parts)
        if not parts and not folder:
            raise OutOfScope("Enter a file path")
        for part in parts:
            if (
                part in ("", ".", "..")
                or part != part.rstrip(" .")
                or _RESERVED.match(part)
                or _FORBIDDEN.intersection(part)
            ):
                raise OutOfScope("That path name is not allowed")
        if parts and parts[0].casefold() == STATE:
            raise OutOfScope("JARVIS workspace state is not accessible")
        if write and any(part.casefold() == ".git" for part in parts):
            raise OutOfScope("Writing inside .git is not allowed")
        current = self.root
        for index, part in enumerate(parts):
            current = current / part
            try:
                info = os.lstat(current)
            except FileNotFoundError:
                if missing and index == len(parts) - 1:
                    break
                raise OutOfScope("That path does not exist") from None
            except OSError:
                raise OutOfScope("That path cannot be inspected") from None
            if _linked(info):
                raise OutOfScope("Links and junctions are not followed")
        target = self.root.joinpath(*parts)
        try:
            real = target.resolve(strict=False)
        except OSError:
            raise OutOfScope("That path cannot be resolved") from None
        # Equality also refuses 8.3 short names that expand to a different long name.
        if os.path.normcase(real) != os.path.normcase(target) or not real.is_relative_to(self.root):
            raise OutOfScope("That path resolves outside its name")
        return target, "/".join(parts) or "."

    def _existing(self, path: Path) -> bytes | None:
        """Current bytes of a regular, singly linked file, or None if absent."""
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        if _linked(info) or not stat.S_ISREG(info.st_mode):
            raise OutOfScope("Only regular files can be used")
        if info.st_nlink > 1:
            raise OutOfScope("Hard-linked files are refused because they may alias other files")
        if info.st_size > MAX_FILE:
            raise Unsupported(f"Files over {MAX_FILE // 1048576} MiB are not supported")
        with open(path, "rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise Unsupported(f"Files over {MAX_FILE // 1048576} MiB are not supported")
        return data

    # Reads ---------------------------------------------------------------------------

    def read_bytes(self, relative: str) -> bytes:
        path, _ = self.resolve(relative)
        data = self._existing(path)
        if data is None:
            raise OutOfScope("That path does not exist")
        return data

    def read_text(self, relative: str) -> str:
        data = self.read_bytes(relative)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Unsupported("That file is not UTF-8 text") from None
        if "\x00" in text:
            raise Unsupported("That file is not UTF-8 text")
        return text

    def list(self, relative: str = ".") -> list[Entry]:
        path, name = self.resolve(relative, folder=True)
        if not path.is_dir():
            raise OutOfScope("That path is not a folder")
        entries = []
        with os.scandir(path) as items:
            for item in items:
                if name == "." and item.name.casefold() == STATE:
                    continue
                if len(entries) >= MAX_ENTRIES:
                    break
                info = item.stat(follow_symlinks=False)
                if _linked(info):
                    kind, size = "link (not followed)", None
                elif stat.S_ISDIR(info.st_mode):
                    kind, size = "folder", None
                elif stat.S_ISREG(info.st_mode):
                    kind, size = "file", info.st_size
                else:
                    kind, size = "other", None
                entries.append(Entry(item.name, kind, size))
        return sorted(entries, key=lambda entry: (entry.kind != "folder", entry.name.casefold()))

    def walk(self, limit: int = 5000, skip: frozenset[str] = frozenset()) -> list[str]:
        """Relative names of regular files, without following links or entering state."""
        found: list[str] = []
        pending = [self.root]
        while pending and len(found) < limit:
            folder = pending.pop()
            try:
                items = sorted(os.scandir(folder), key=lambda item: item.name)
            except OSError:
                continue
            for item in items:
                if folder == self.root and item.name.casefold() == STATE:
                    continue
                info = item.stat(follow_symlinks=False)
                if _linked(info):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    if item.name.casefold() not in skip:
                        pending.append(Path(item.path))
                elif stat.S_ISREG(info.st_mode):
                    found.append(Path(item.path).relative_to(self.root).as_posix())
                    if len(found) >= limit:
                        break
        return sorted(found)

    # Changes -------------------------------------------------------------------------

    def _backup_path(self, change_id: str) -> Path:
        return self._state / "undo" / f"{change_id}.bak"

    def _atomic_write(self, path: Path, data: bytes, change_id: str) -> None:
        temporary = path.with_name(f".{path.name}.{change_id}.jarvis-tmp")
        try:
            with open(temporary, "xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def _record(self, change: Change) -> Change:
        with open(self._state / "journal.jsonl", "a", encoding="utf-8") as stream:
            stream.write(json.dumps(asdict(change), sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return change

    def _new_change(
        self, operation: str, name: str, before: bytes | None, after: str | None, **extra
    ) -> tuple[str, Callable[[], Change]]:
        change_id = uuid.uuid4().hex[:12]

        def make() -> Change:
            if before is not None:
                with open(self._backup_path(change_id), "xb") as stream:
                    stream.write(before)
                    stream.flush()
                    os.fsync(stream.fileno())
            return Change(
                change_id,
                operation,
                name,
                None if before is None else sha256(before),
                after,
                int(self.clock()),
                **extra,
            )

        return change_id, make

    def write(self, relative: str, data: bytes, approve: Approver, *, preview: str = "") -> Change:
        """Create or replace one file after approval of its exact old and new hashes."""
        if type(data) is not bytes or len(data) > MAX_FILE:
            raise Unsupported(f"Write 0 to {MAX_FILE // 1048576} MiB of bytes")
        path, name = self.resolve(relative, write=True, missing=True)
        before = self._existing(path)
        after = sha256(data)
        if before is not None and sha256(before) == after:
            raise Unsupported("The file already has this content")

        def binding() -> dict:
            fresh, fresh_name = self.resolve(relative, write=True, missing=True)
            current = self._existing(fresh)
            return {
                "operation": "write",
                "path": fresh_name,
                "before": None if current is None else sha256(current),
                "after": after,
                "size": len(data),
            }

        change_id, make = self._new_change("write", name, before, after)

        def effect() -> Change:
            change = make()
            self._atomic_write(path, data, change_id)
            return self._record(change)

        verb = "Create" if before is None else "Replace"
        summary = f"{verb} {name} with {len(data):,} bytes. Undo restores the previous state."
        return self.gate.authorize(Operation.WRITE, binding, summary, preview, approve, effect)

    def delete(self, relative: str, approve: Approver) -> Change:
        """Delete one file. Its bytes are kept as a backup so the change can be undone."""
        path, name = self.resolve(relative, write=True)
        before = self._existing(path)
        if before is None:
            raise OutOfScope("That path does not exist")

        def binding() -> dict:
            fresh, fresh_name = self.resolve(relative, write=True)
            current = self._existing(fresh)
            return {
                "operation": "delete",
                "path": fresh_name,
                "before": None if current is None else sha256(current),
            }

        _, make = self._new_change("delete", name, before, None)

        def effect() -> Change:
            change = make()
            os.remove(path)
            return self._record(change)

        summary = f"Delete {name} ({len(before):,} bytes). A backup is kept for undo."
        return self.gate.authorize(Operation.DELETE, binding, summary, "", approve, effect)

    def history(self, limit: int = 50) -> list[Change]:
        journal = self._state / "journal.jsonl"
        if not journal.exists():
            return []
        changes = []
        with open(journal, encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                if index >= MAX_JOURNAL:
                    break
                try:
                    changes.append(Change(**json.loads(line)))
                except (ValueError, TypeError):
                    raise Unsupported("The workspace journal is damaged") from None
        return changes[-limit:][::-1] if limit else changes

    def undo(self, change_id: str, approve: Approver) -> Change:
        """Restore the state before one change, only if the file still matches its result."""
        if type(change_id) is not str or not _ID.fullmatch(change_id):
            raise Unsupported("Enter a change ID from the history")
        changes = self.history(limit=0)
        original = next((item for item in changes if item.id == change_id), None)
        if original is None or original.operation == "undo":
            raise Unsupported("No reversible change has that ID")
        if any(item.reverses == change_id for item in changes):
            raise Unsupported("That change was already undone")
        restore = None
        if original.before is not None:
            try:
                restore = self._backup_path(change_id).read_bytes()
            except OSError:
                raise Unsupported("The backup for that change is missing") from None
            if sha256(restore) != original.before:
                raise Unsupported("The backup for that change is damaged")
        path, name = self.resolve(original.path, write=True, missing=True)
        current = self._existing(path)
        if (None if current is None else sha256(current)) != original.after:
            raise Unsupported("The file changed after that change. Undo would overwrite it")

        def binding() -> dict:
            fresh, fresh_name = self.resolve(original.path, write=True, missing=True)
            now = self._existing(fresh)
            return {
                "operation": "undo",
                "change": change_id,
                "path": fresh_name,
                "current": None if now is None else sha256(now),
                "restore": original.before,
            }

        new_id, make = self._new_change("undo", name, current, original.before, reverses=change_id)

        def effect() -> Change:
            change = make()
            if restore is None:
                os.remove(path)
            else:
                self._atomic_write(path, restore, new_id)
            return self._record(change)

        action = "Remove" if restore is None else "Restore the previous version of"
        summary = f"{action} {name}, reversing change {change_id}."
        return self.gate.authorize(Operation.UNDO, binding, summary, "", approve, effect)
