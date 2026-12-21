"""Installed-release integrity, versioned data, backups and data rollback.

An installed release keeps program files under the install folder and data under the
per-user home (see `core.config.resolve_home`). The installer replaces program files on
upgrade and rollback. This module handles the data side:

- `verify` compares installed program files with the manifest written at build time.
- `prepare` records the data format and the release that last used the data. When the
  release changes, it first copies the data to `backups/`, then runs any migrations.
  Data written by a newer format is refused, so a rolled-back release never opens it.
- `restore` puts a backup back. It needs the shared emergency stop latched, so no JARVIS
  process is working, and it first saves the current data as another backup.

Usage: python -m apps.backend.release verify | status | prepare | backups | restore NAME
"""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path, PurePosixPath

from . import emergency
from .core.config import CODE_ROOT, HOME, RELEASE_MANIFEST
from .version import DATA_FORMAT, VERSION

log = logging.getLogger("jarvis")

PRODUCT = "JARVIS"
ROOTS = ("app", "runtime")
MAX_FILES = 20_000
FORMAT_FILE = "format.json"
BACKUP_META = "backup.json"
STOP_FLAG = "emergency.stop"
LOCK_FILE = "release.lock"
# Instance locks and the stop belong to running processes, never to a backup.
_SKIPPED_SUFFIXES = (".lock", "-journal", "-wal", "-shm", ".restoring")
_VERSION = re.compile(r"\d+\.\d+\.\d+")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_BACKUP = re.compile(r"\d{8}T\d{6}Z-(?:\d+\.\d+\.\d+|unknown)-f\d+(?:-\d+)?")
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_STOPPED = emergency.EXIT_STOPPED

Migration = Callable[[Path], None]
# MIGRATIONS[n] upgrades data from format n to n + 1 in place. Format 1 is the first release.
MIGRATIONS: dict[int, Migration] = {}


class ReleaseError(Exception):
    """Safe to show. Never includes file contents."""


class NotInstalled(ReleaseError):
    pass


class DataTooNew(ReleaseError):
    pass


class DataBusy(ReleaseError):
    pass


class NotStopped(ReleaseError):
    pass


# Program integrity


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    # Most packaged modules are small. Avoid a large allocation for every
    # read, including the final EOF probe. Raw reads can be short.
    with open(path, "rb", buffering=0) as stream:
        while chunk := stream.read(64 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _is_link(entry: os.DirEntry) -> bool:
    return entry.is_symlink() or entry.is_junction()


def _walk(install: Path) -> Iterator[tuple[str, Path | None]]:
    """Yield (relative name, path) for regular files, and (name, None) for anything else."""
    for root in ROOTS:
        pending = [(install / root, root)]
        while pending:
            folder, prefix = pending.pop()
            try:
                entries = sorted(os.scandir(folder), key=lambda e: e.name)
            except FileNotFoundError:
                continue
            for entry in entries:
                name = f"{prefix}/{entry.name}"
                if _is_link(entry):
                    yield name, None
                elif entry.is_dir(follow_symlinks=False):
                    pending.append((Path(entry.path), name))
                elif stat.S_ISREG(entry.stat(follow_symlinks=False).st_mode):
                    yield name, Path(entry.path)
                else:
                    yield name, None


def build_manifest(install: Path, *, version: str, python: str) -> dict:
    """List every program file with its digest. The manifest itself is not listed."""
    files = {}
    own = f"app/{RELEASE_MANIFEST}"
    for name, path in _walk(Path(install)):
        if name == own:
            continue
        if path is None:
            raise ReleaseError("Links and special files cannot be released")
        files[name] = sha256(path)
    if not files or len(files) > MAX_FILES:
        raise ReleaseError("Unexpected number of program files")
    return {
        "product": PRODUCT,
        "version": version,
        "data_format": DATA_FORMAT,
        "python": python,
        "files": files,
    }


def _valid_name(name: object) -> bool:
    if type(name) is not str or "\\" in name or ":" in name:
        return False
    parts = PurePosixPath(name).parts
    return (
        len(parts) >= 2
        and parts[0] in ROOTS
        and all(part not in {"", ".", ".."} for part in parts)
        and PurePosixPath(name).as_posix() == name
    )


def load_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NotInstalled("This copy of JARVIS is not an installed release") from None
    except (OSError, UnicodeError, ValueError):
        raise ReleaseError("The release manifest cannot be read") from None
    if type(manifest) is not dict:
        raise ReleaseError("The release manifest is malformed")
    files = manifest.get("files")
    if (
        manifest.get("product") != PRODUCT
        or type(manifest.get("version")) is not str
        or not _VERSION.fullmatch(manifest["version"])
        or type(manifest.get("data_format")) is not int
        or type(manifest.get("python")) is not str
        or type(files) is not dict
        or not 0 < len(files) <= MAX_FILES
        or not all(
            _valid_name(k) and type(v) is str and _DIGEST.fullmatch(v) for k, v in files.items()
        )
    ):
        raise ReleaseError("The release manifest is malformed")
    return manifest


@dataclass(frozen=True)
class Verification:
    version: str
    checked: int
    missing: tuple[str, ...]
    changed: tuple[str, ...]
    unexpected: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not (self.missing or self.changed or self.unexpected)


def verify(install: Path) -> Verification:
    """Compare program files with the manifest. Detects damage, not a local attacker."""
    install = Path(install)
    manifest = load_manifest(install / "app" / RELEASE_MANIFEST)
    expected: Mapping[str, str] = manifest["files"]
    own = f"app/{RELEASE_MANIFEST}"
    seen, changed, unexpected = set(), [], []

    def eligible() -> Iterator[tuple[str, Path]]:
        for name, path in _walk(install):
            if name == own:
                continue
            if name not in expected or path is None:
                unexpected.append(name)
                continue
            seen.add(name)
            yield name, path

    def mismatches(group: tuple[tuple[str, Path], ...]) -> list[str]:
        failures = []
        for name, path in group:
            try:
                if sha256(path) != expected[name]:
                    failures.append(name)
            except OSError:
                failures.append(name)
        return failures

    # Bound open files and queued work. map preserves traversal order even
    # when a later file finishes first. Only this thread updates the report.
    with ThreadPoolExecutor(max_workers=4) as readers:
        for batch in batched(eligible(), 128):
            for failures in readers.map(mismatches, batched(batch, 8)):
                changed.extend(failures)
    missing = sorted(set(expected) - seen)
    result = Verification(
        manifest["version"], len(expected), tuple(missing), tuple(changed), tuple(unexpected)
    )
    if result.ok:
        log.info("release_verified")
    else:
        log.info("release_verify_failed")
    return result


# Versioned data


@dataclass(frozen=True)
class DataState:
    format: int
    version: str  # "unknown" for data that predates the format marker


def _write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + ".restoring")
    temporary.write_text(json.dumps(value, sort_keys=True, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _state(value: object) -> DataState:
    if (
        type(value) is not dict
        or type(value.get("format")) is not int
        or value["format"] < 1
        or type(value.get("version")) is not str
        or not (value["version"] == "unknown" or _VERSION.fullmatch(value["version"]))
    ):
        raise ReleaseError("The data format record is malformed")
    return DataState(value["format"], value["version"])


def read_state(data: Path) -> DataState | None:
    try:
        text = (Path(data) / FORMAT_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise ReleaseError("The data format record cannot be read") from None
    try:
        return _state(json.loads(text))
    except ValueError:
        raise ReleaseError("The data format record is malformed") from None


def _skipped(path: Path) -> bool:
    return path.name == STOP_FLAG or path.name.endswith(_SKIPPED_SUFFIXES)


def _data_files(data: Path) -> list[Path]:
    """Regular files under data/, relative, without locks, journals or the stop flag."""
    found = []
    pending = [Path(data)]
    while pending:
        folder = pending.pop()
        try:
            entries = list(os.scandir(folder))
        except FileNotFoundError:
            continue
        for entry in entries:
            path = Path(entry.path)
            if _is_link(entry):
                raise ReleaseError("Links inside the data folder are not supported")
            if entry.is_dir(follow_symlinks=False):
                pending.append(path)
            elif not _skipped(path):
                found.append(path.relative_to(data))
    return sorted(found)


@contextmanager
def _exclusive(data: Path) -> Iterator[None]:
    """One prepare or restore at a time. The OS releases the lock if the process dies."""
    data.mkdir(parents=True, exist_ok=True)
    try:
        handle = open(data / LOCK_FILE, "a+b")  # noqa: SIM115 - held for the block
    except OSError:
        raise DataBusy("The data folder cannot be locked") from None
    try:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DataBusy("Another JARVIS process is updating the data folder") from None
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
    finally:
        handle.close()


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".sqlite3":
        # A consistent snapshot, including committed work another reader might hold open.
        uri = source.resolve().as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(uri, uri=True, timeout=3)) as src,
            closing(sqlite3.connect(target)) as dst,
        ):
            src.backup(dst)
    else:
        shutil.copy2(source, target)


def _backup(home: Path, state: DataState, clock: Callable[[], float]) -> str:
    data = home / "data"
    backups = home / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(clock(), UTC).strftime("%Y%m%dT%H%M%SZ")
    base = f"{stamp}-{state.version}-f{state.format}"
    name, serial = base, 1
    while (backups / name).exists() or (backups / f"{name}.partial").exists():
        serial += 1
        name = f"{base}-{serial}"
    staging = backups / f"{name}.partial"
    try:
        staging.mkdir()
        for relative in _data_files(data):
            _copy(data / relative, staging / relative)
        _write_json(
            staging / BACKUP_META,
            {"format": state.format, "version": state.version, "created": int(clock())},
        )
        os.rename(staging, backups / name)
    except (OSError, sqlite3.Error):
        shutil.rmtree(staging, ignore_errors=True)
        raise ReleaseError("The data backup could not be written. Nothing was changed") from None
    log.info("data_backed_up")
    return name


@dataclass(frozen=True)
class Prepared:
    outcome: str  # new, current or updated
    previous: DataState | None
    backup: str | None


def prepare(
    home: Path = HOME,
    *,
    version: str = VERSION,
    data_format: int = DATA_FORMAT,
    migrations: Mapping[int, Migration] = MIGRATIONS,
    clock: Callable[[], float] = time.time,
) -> Prepared:
    """Make the data folder ready for this release, backing it up before any change."""
    home = Path(home)
    data = home / "data"
    with _exclusive(data):
        state = read_state(data)
        if state is None:
            if not _data_files(data):
                _write_json(data / FORMAT_FILE, {"format": data_format, "version": version})
                log.info("data_prepared")
                return Prepared("new", None, None)
            # Data from before the marker existed is the first format.
            state = DataState(1, "unknown")
        if state.format > data_format:
            log.info("data_too_new")
            raise DataTooNew(
                "This data was written by a newer JARVIS. Install that release again, "
                "or restore a backup made before it."
            )
        if state.format == data_format and state.version == version:
            return Prepared("current", state, None)
        name = _backup(home, state, clock)
        for step in range(state.format, data_format):
            if step not in migrations:
                raise ReleaseError(f"No migration from data format {step}")
            migrations[step](data)
            _write_json(data / FORMAT_FILE, {"format": step + 1, "version": version})
        _write_json(data / FORMAT_FILE, {"format": data_format, "version": version})
        log.info("data_prepared")
        return Prepared("updated", state, name)


def list_backups(home: Path = HOME) -> list[tuple[str, DataState]]:
    found = []
    try:
        entries = sorted(os.scandir(Path(home) / "backups"), key=lambda e: e.name)
    except FileNotFoundError:
        return []
    for entry in entries:
        if not _BACKUP.fullmatch(entry.name) or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            meta = json.loads((Path(entry.path) / BACKUP_META).read_text(encoding="utf-8"))
            found.append((entry.name, _state(meta)))
        except (OSError, ValueError, ReleaseError):
            continue
    return found


def restore(
    home: Path,
    name: str,
    *,
    data_format: int = DATA_FORMAT,
    clock: Callable[[], float] = time.time,
) -> str:
    """Replace the data with a backup. Returns the name of the backup of the replaced data."""
    home = Path(home)
    data = home / "data"
    if not emergency.active(data / STOP_FLAG):
        raise NotStopped("Latch the emergency stop before restoring, so no JARVIS process works")
    if type(name) is not str or not _BACKUP.fullmatch(name):
        raise ReleaseError("Unknown backup")
    source = home / "backups" / name
    try:
        meta = _state(json.loads((source / BACKUP_META).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise ReleaseError("Unknown backup") from None
    if meta.format > data_format:
        raise DataTooNew("That backup was written by a newer JARVIS")
    with _exclusive(data):
        current = read_state(data) or DataState(1, "unknown")
        saved = _backup(home, current, clock)
        wanted = {p for p in _data_files(source) if p != Path(BACKUP_META)}
        try:
            for relative in _data_files(data):
                if relative not in wanted:
                    (data / relative).unlink()
            for relative in sorted(wanted):
                target = data / relative
                staged = target.with_name(target.name + ".restoring")
                _copy(source / relative, staged)
                for suffix in ("-journal", "-wal", "-shm"):
                    target.with_name(target.name + suffix).unlink(missing_ok=True)
                os.replace(staged, target)
            _write_json(data / FORMAT_FILE, {"format": meta.format, "version": meta.version})
        except (OSError, sqlite3.Error):
            raise ReleaseError(
                f"The restore stopped part way. The data before it is in backup {saved}"
            ) from None
    log.info("data_restored")
    return saved


# Command line


def _print_verification(result: Verification) -> None:
    if result.ok:
        print(f"JARVIS {result.version}: all {result.checked} program files match the manifest.")
        return
    print(f"JARVIS {result.version}: program files do not match the manifest.", file=sys.stderr)
    for label, names in (
        ("Missing", result.missing),
        ("Changed", result.changed),
        ("Unexpected", result.unexpected),
    ):
        for item in names[:20]:
            print(f"  {label}: {item}", file=sys.stderr)
        if len(names) > 20:
            print(f"  {label}: {len(names) - 20} more", file=sys.stderr)
    print("Reinstall this release to repair it.", file=sys.stderr)


def main(
    arguments: list[str] | None = None,
    *,
    home: Path = HOME,
    install: Path = CODE_ROOT.parent,
) -> int:
    from .core.logging import configure_logging

    configure_logging("WARNING")
    arguments = sys.argv[1:] if arguments is None else arguments
    command = arguments[0] if arguments else ""
    try:
        if command == "verify" and len(arguments) == 1:
            result = verify(install)
            _print_verification(result)
            return 0 if result.ok else EXIT_FAILED
        if command == "status" and len(arguments) == 1:
            state = read_state(home / "data")
            print(f"JARVIS {VERSION}, data format {DATA_FORMAT}.")
            if state is None:
                print("Data has not been prepared by a release.")
            else:
                print(f"Data: format {state.format}, last used by {state.version}.")
            print(f"Backups: {len(list_backups(home))}.")
            return 0
        if command == "prepare" and len(arguments) == 1:
            prepared = prepare(home)
            if prepared.backup:
                print(f"Data updated for {VERSION}. Previous data saved as {prepared.backup}.")
            else:
                print(f"Data ready for {VERSION}.")
            return 0
        if command == "backups" and len(arguments) == 1:
            for name, state in list_backups(home):
                print(f"{name}  format {state.format}, from {state.version}")
            return 0
        if command == "restore" and len(arguments) == 2:
            print("Restoring replaces all JARVIS data with the backup. The current data is saved.")
            if not sys.stdin.isatty():
                print("Restoring needs an interactive terminal. Nothing changed.", file=sys.stderr)
                return EXIT_FAILED
            try:
                answer = input("Type RESTORE to continue: ")
            except EOFError:
                answer = ""
            if answer.strip() != "RESTORE":
                print("Nothing changed.", file=sys.stderr)
                return EXIT_FAILED
            saved = restore(home, arguments[1])
            print(f"Restored. The replaced data is in backup {saved}.")
            print("Install the matching release if needed, then clear the emergency stop.")
            return 0
    except NotStopped as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_STOPPED
    except ReleaseError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    print(
        "Usage: python -m apps.backend.release verify | status | prepare | backups | restore NAME",
        file=sys.stderr,
    )
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
