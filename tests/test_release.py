"""Phase 15: installed layout, release integrity, versioned data, backups and data rollback."""

import hashlib
import json
import re
import sqlite3
import tomllib
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from apps.backend import release
from apps.backend.core.config import BUNDLE_ID, resolve_home
from apps.backend.version import DATA_FORMAT, VERSION
from apps.backend.voice import whisper
from scripts import build_release, release_probe

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "apps" / "desktop"
SECRET = "synthetic-private-note-7f3a"


def clock():
    return 1_800_000_000.0


# Version and layout


def test_every_build_file_carries_the_same_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION)
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    cargo = tomllib.loads((DESKTOP / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8"))
    package = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == VERSION
    assert cargo["package"]["version"] == VERSION
    assert package["version"] == VERSION
    tauri = json.loads((DESKTOP / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert tauri["identifier"] == BUNDLE_ID
    assert "version" not in tauri  # Taken from Cargo.toml


def test_release_bundle_is_per_user_offline_and_keeps_downgrades():
    config = json.loads(
        (DESKTOP / "src-tauri" / "tauri.release.conf.json").read_text(encoding="utf-8")
    )
    windows = config["bundle"]["windows"]
    assert config["bundle"]["targets"] == ["nsis"]
    assert windows["nsis"]["installMode"] == "currentUser"
    assert windows["webviewInstallMode"] == {"type": "skip"}
    assert windows["allowDowngrades"] is True


def test_checkout_uses_itself_and_an_installed_release_uses_the_user_folder(tmp_path):
    assert resolve_home(tmp_path, {}) == tmp_path
    (tmp_path / "release.json").write_text("{}", encoding="utf-8")
    local = tmp_path / "Local"
    assert resolve_home(tmp_path, {"LOCALAPPDATA": str(local)}) == local / BUNDLE_ID
    for broken in ({}, {"LOCALAPPDATA": ""}, {"LOCALAPPDATA": "relative\\path"}):
        with pytest.raises(RuntimeError):
            resolve_home(tmp_path, broken)


def test_the_checkout_is_not_mistaken_for_an_installed_release():
    assert not (ROOT / "release.json").exists()
    assert release.main(["verify"], install=ROOT.parent) == release.EXIT_FAILED


# Program integrity


def _install(tmp_path: Path) -> Path:
    install = tmp_path / "JARVIS"
    (install / "app" / "apps" / "backend").mkdir(parents=True)
    (install / "runtime" / "Lib").mkdir(parents=True)
    (install / "app" / "apps" / "backend" / "desktop.py").write_text("print(1)\n")
    (install / "runtime" / "python.exe").write_bytes(b"MZ synthetic")
    (install / "runtime" / "Lib" / "module.py").write_text("x = 1\n")
    (install / "jarvis-desktop.exe").write_bytes(b"signed separately")
    manifest = release.build_manifest(install, version="1.2.3", python="3.14.11")
    (install / "app" / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    return install


def test_manifest_lists_program_files_but_not_itself_or_the_signed_executable(tmp_path):
    install = _install(tmp_path)
    manifest = release.load_manifest(install / "app" / "release.json")
    assert set(manifest["files"]) == {
        "app/apps/backend/desktop.py",
        "runtime/python.exe",
        "runtime/Lib/module.py",
    }
    assert manifest["version"] == "1.2.3" and manifest["data_format"] == DATA_FORMAT
    result = release.verify(install)
    assert result.ok and result.checked == 3


def test_verify_reports_missing_changed_and_unexpected_files(tmp_path, capsys):
    install = _install(tmp_path)
    (install / "runtime" / "Lib" / "module.py").write_text("x = 2\n")
    (install / "runtime" / "python.exe").unlink()
    (install / "app" / "apps" / "extra.py").write_text("")
    result = release.verify(install)
    assert result.changed == ("runtime/Lib/module.py",)
    assert result.missing == ("runtime/python.exe",)
    assert result.unexpected == ("app/apps/extra.py",)
    assert release.main(["verify"], install=install) == release.EXIT_FAILED
    assert "Reinstall" in capsys.readouterr().err


@pytest.mark.parametrize("size", [0, 1, 65535, 65536, 65537, 262145])
def test_release_digest_includes_partial_and_exact_blocks(tmp_path, size):
    content = (bytes(range(256)) * (size // 256 + 1))[:size]
    path = tmp_path / "payload"
    path.write_bytes(content)
    assert release.sha256(path) == hashlib.sha256(content).hexdigest()


def test_verify_reads_every_batch_and_reports_io_errors_in_order(tmp_path, monkeypatch):
    install = _install(tmp_path)
    files = [install / "runtime" / f"{i:03}.dat" for i in range(260)]
    for path in files:
        path.write_bytes(b"original")
    manifest = release.build_manifest(install, version="1.1.1", python="3.14.11")
    (install / "app" / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert release.verify(install).ok
    files[0].write_bytes(b"modified")
    files[-1].write_bytes(b"modified")
    original = release.sha256

    def read(path):
        if path == files[128]:
            raise PermissionError(SECRET)
        return original(path)

    monkeypatch.setattr(release, "sha256", read)
    result = release.verify(install)
    assert not result.ok and result.checked == 263
    assert result.changed == ("runtime/000.dat", "runtime/128.dat", "runtime/259.dat")
    assert not result.missing and not result.unexpected
    assert SECRET not in repr(result)


def test_malformed_manifests_are_refused(tmp_path):
    install = _install(tmp_path)
    path = install / "app" / "release.json"
    good = json.loads(path.read_text(encoding="utf-8"))
    for name in ("../escape.py", "app\\x.py", "other/x.py", "app", "C:/x", "app/./x"):
        bad = dict(good, files={name: "0" * 64})
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(release.ReleaseError):
            release.verify(install)
    for bad in (dict(good, version="1.2"), dict(good, product="Other"), [], dict(good, files={})):
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(release.ReleaseError):
            release.verify(install)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(release.ReleaseError):
        release.verify(install)


# Versioned data


def _memory(data: Path, text: str) -> None:
    data.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(data / "memory.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS note (text TEXT)")
        db.execute("DELETE FROM note")
        db.execute("INSERT INTO note VALUES (?)", (text,))


def _read_memory(data: Path) -> str:
    with closing(sqlite3.connect(data / "memory.sqlite3")) as db:
        return db.execute("SELECT text FROM note").fetchone()[0]


def test_first_use_records_the_format_without_a_backup(tmp_path):
    prepared = release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    assert prepared.outcome == "new" and prepared.backup is None
    assert release.read_state(tmp_path / "data") == release.DataState(1, "1.0.0")
    again = release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    assert again.outcome == "current"
    assert release.list_backups(tmp_path) == []


def test_another_release_backs_up_data_before_using_it(tmp_path):
    data = tmp_path / "data"
    release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    _memory(data, SECRET)
    (data / "emergency.stop").write_bytes(b"")
    (data / "automation.lock").write_bytes(b"")
    prepared = release.prepare(tmp_path, version="1.0.1", data_format=1, clock=clock)
    assert prepared.outcome == "updated"
    assert prepared.previous == release.DataState(1, "1.0.0")
    ((name, state),) = release.list_backups(tmp_path)
    assert name == prepared.backup == "20270115T080000Z-1.0.0-f1"
    assert state == release.DataState(1, "1.0.0")
    saved = tmp_path / "backups" / name
    assert _read_memory(saved) == SECRET
    # The stop and instance locks belong to running processes, never to a backup.
    assert not (saved / "emergency.stop").exists() and not (saved / "automation.lock").exists()
    assert release.read_state(data) == release.DataState(1, "1.0.1")
    # Going back to the earlier release backs up again, so either direction can be undone.
    back = release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    assert back.backup == "20270115T080000Z-1.0.1-f1"
    # A second backup from the same release in the same second gets its own name.
    again = release.prepare(tmp_path, version="1.0.1", data_format=1, clock=clock)
    assert again.backup == "20270115T080000Z-1.0.0-f1-2"


def test_unmarked_existing_data_is_backed_up_as_the_first_format(tmp_path):
    _memory(tmp_path / "data", SECRET)
    prepared = release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    assert prepared.outcome == "updated"
    assert prepared.previous == release.DataState(1, "unknown")
    assert release.list_backups(tmp_path)[0][1] == release.DataState(1, "unknown")


def test_migrations_run_in_order_after_the_backup(tmp_path):
    data = tmp_path / "data"
    release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    _memory(data, "format one")
    calls = []

    def step(n):
        def migrate(folder: Path) -> None:
            assert release.list_backups(tmp_path), "backup must exist first"
            calls.append(n)
            _memory(folder, f"format {n + 1}")

        return migrate

    prepared = release.prepare(
        tmp_path, version="2.0.0", data_format=3, migrations={1: step(1), 2: step(2)}, clock=clock
    )
    assert calls == [1, 2] and _read_memory(data) == "format 3"
    assert release.read_state(data) == release.DataState(3, "2.0.0")
    assert _read_memory(tmp_path / "backups" / prepared.backup) == "format one"


def test_a_missing_migration_stops_before_changing_data(tmp_path):
    release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    with pytest.raises(release.ReleaseError):
        release.prepare(tmp_path, version="2.0.0", data_format=2, migrations={}, clock=clock)
    assert release.read_state(tmp_path / "data") == release.DataState(1, "1.0.0")


def test_an_earlier_release_refuses_data_from_a_newer_format(tmp_path, capsys):
    release.prepare(tmp_path, version="2.0.0", data_format=2, migrations={1: lambda _: None})
    with pytest.raises(release.DataTooNew):
        release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    assert release.read_state(tmp_path / "data").format == 2
    assert release.list_backups(tmp_path) == []
    assert release.main(["prepare"], home=tmp_path) == release.EXIT_FAILED
    assert "newer JARVIS" in capsys.readouterr().err


def test_a_malformed_format_record_is_refused(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for text in ("{", '{"format": 0, "version": "1.0.0"}', '{"format": 1, "version": "x"}'):
        (data / release.FORMAT_FILE).write_text(text, encoding="utf-8")
        with pytest.raises(release.ReleaseError):
            release.prepare(tmp_path, version="1.0.0", data_format=1)


def test_a_concurrent_prepare_is_refused(tmp_path):
    with release._exclusive(tmp_path / "data"), pytest.raises(release.DataBusy):
        release.prepare(tmp_path, version="1.0.0", data_format=1)


# Data rollback


def _two_versions(tmp_path: Path) -> str:
    data = tmp_path / "data"
    release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    _memory(data, "before upgrade")
    prepared = release.prepare(tmp_path, version="1.0.1", data_format=1, clock=clock)
    _memory(data, "after upgrade")
    (data / "added-later.json").write_text("{}", encoding="utf-8")
    return prepared.backup


def test_restore_needs_the_emergency_stop(tmp_path):
    name = _two_versions(tmp_path)
    with pytest.raises(release.NotStopped):
        release.restore(tmp_path, name, data_format=1)
    assert _read_memory(tmp_path / "data") == "after upgrade"


def test_restore_puts_a_backup_back_and_saves_the_replaced_data(tmp_path):
    data = tmp_path / "data"
    name = _two_versions(tmp_path)
    (data / "emergency.stop").write_bytes(b"")
    saved = release.restore(tmp_path, name, data_format=1, clock=clock)
    assert _read_memory(data) == "before upgrade"
    assert not (data / "added-later.json").exists()
    assert release.read_state(data) == release.DataState(1, "1.0.0")
    # The stop stays latched until the operator clears it.
    assert (data / "emergency.stop").exists()
    assert _read_memory(tmp_path / "backups" / saved) == "after upgrade"
    assert (tmp_path / "backups" / saved / "added-later.json").exists()
    assert not list(data.rglob("*.restoring"))


def test_app_registry_is_backed_up_and_rolled_back_with_the_data(tmp_path):
    from apps.backend.hands import registry

    data = tmp_path / "data"
    environ = {"SystemRoot": r"C:\Windows", "ProgramFiles": r"C:\Program Files"}
    signed = {"notepad": replace(registry.preset("notepad", environ), signer="CN=Test")}
    release.prepare(tmp_path, version="1.0.0", data_format=1, clock=clock)
    registry.save(signed, data / "apps.json")
    backup = release.prepare(tmp_path, version="1.0.1", data_format=1, clock=clock).backup
    # Phase 17 adds a file, not a format: the registry is ordinary versioned data.
    assert registry.load(tmp_path / "backups" / backup / "apps.json") == signed
    (data / "apps.json").unlink()
    (data / "emergency.stop").write_bytes(b"")
    release.restore(tmp_path, backup, data_format=1, clock=clock)
    assert registry.load(data / "apps.json") == signed


def test_restore_refuses_unknown_names_and_newer_backups(tmp_path):
    name = _two_versions(tmp_path)
    (tmp_path / "data" / "emergency.stop").write_bytes(b"")
    for bad in ("..", "../data", "x", f"{name}/..", "20270115T080000Z-1.0.0-f1-9"):
        with pytest.raises(release.ReleaseError):
            release.restore(tmp_path, bad, data_format=1)
    with pytest.raises(release.DataTooNew):
        release.restore(tmp_path, name, data_format=0)
    assert _read_memory(tmp_path / "data") == "after upgrade"


def test_restore_cli_needs_an_interactive_confirmation(tmp_path, monkeypatch, capsys):
    name = _two_versions(tmp_path)
    (tmp_path / "data" / "emergency.stop").write_bytes(b"")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert release.main(["restore", name], home=tmp_path) == release.EXIT_FAILED
    assert "interactive" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert release.main(["restore", name], home=tmp_path) == release.EXIT_FAILED
    assert _read_memory(tmp_path / "data") == "after upgrade"


def test_cli_output_and_logs_carry_no_data_content(tmp_path, capsys):
    data = tmp_path / "data"
    _memory(data, SECRET)
    assert release.main(["prepare"], home=tmp_path) == 0
    assert release.main(["status"], home=tmp_path) == 0
    assert release.main(["backups"], home=tmp_path) == 0
    assert release.main(["unknown"], home=tmp_path) == release.EXIT_USAGE
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    assert "format 1" in out.out


def test_the_desktop_shell_mirrors_the_backend_layout():
    shell = (DESKTOP / "src-tauri" / "src" / "shell.rs").read_text(encoding="utf-8")
    assert f'const BUNDLE_ID: &str = "{BUNDLE_ID}";' in shell
    assert 'dir.join("app").join("release.json")' in shell
    assert 'dir.join("runtime").join("python.exe")' in shell
    assert 'home.join("data").join("emergency.stop")' in shell
    # The installed shell prepares data before the first question, and only then.
    assert '"apps.backend.release", "prepare"' in shell


def test_release_includes_voice_and_control_without_model_payload(tmp_path):
    assert set(build_release.EXTRAS) == {"backend", "documents", "voice"}
    assert whisper.MODEL == resolve_home() / "models" / "whisper" / whisper.NAME
    files = build_release.source_files(allow_dirty=True)
    build_release.stage_app(tmp_path, files, VERSION)
    backend = tmp_path / "app/apps/backend"
    for name in (
        "voice/pipe.py",
        "voice/whisper.py",
        "voice/speech.ps1",
        "realtime/geometry.py",
        "realtime/sources.py",
        "hands/pipe.py",
        "hands/hands.ps1",
        "hands/Hands.cs",
    ):
        assert (backend / name).is_file()
    assert not list(tmp_path.rglob("*.bin"))


def test_voice_signing_rejects_shared_files_before_touching_them(tmp_path, monkeypatch):
    packages = tmp_path / "runtime/Lib/site-packages"
    (packages / "numpy.libs").mkdir(parents=True)
    names = [
        "ggml-base.dll",
        "ggml-cpu.dll",
        "ggml-main.dll",
        "whisper-main.dll",
        "numpy.libs/libscipy_openblas.dll",
    ]
    for name in names:
        (packages / name).write_bytes(b"fixture")
    calls = []
    monkeypatch.setattr(build_release, "signtool", lambda: "test-signer")
    monkeypatch.setattr(build_release, "run", calls.append)
    cache = tmp_path / "cache"
    cache.hardlink_to(packages / names[0])
    with pytest.raises(build_release.BuildError, match="private"):
        build_release.sign_voice_libraries(tmp_path, "test")
    assert calls == []
    cache.unlink()
    build_release.sign_voice_libraries(tmp_path, "test")
    assert set(calls[0][-5:]) == {str(packages / name) for name in names}


def test_release_memory_probe_checks_result(monkeypatch):
    pytest.importorskip("numpy")
    from apps.backend.memory import store

    release_probe.memory()
    monkeypatch.setattr(store, "_scores", lambda *_: {})
    with pytest.raises(RuntimeError, match="ranking"):
        release_probe.memory()


@pytest.mark.parametrize("second", [[True, False], [False], [True, True]])
def test_release_geometry_probe_rechecks_and_closes(monkeypatch, second):
    from apps.backend.realtime import sources

    closed = []

    async def samples():
        try:
            yield [{"primary": True}]
            yield [{"primary": value} for value in second]
        finally:
            closed.append(True)

    monkeypatch.setattr(sources, "layouts", samples)
    if second.count(True) == 1:
        release_probe.geometry()
    else:
        with pytest.raises(RuntimeError, match="primary display"):
            release_probe.geometry()
    assert closed == [True]
