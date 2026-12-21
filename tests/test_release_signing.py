"""Offline signing contracts. Never query a certificate store or sign a file."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import build_release as build
from scripts import check_signing
from scripts import release_signing as signing

PIN = "A1" * 20
URL = "https://timestamp.example.invalid/tsa"
ARGS = ["--thumbprint", PIN, "--timestamp-url", URL]


@pytest.fixture
def policy():
    return signing.ProductionSigner(Path("signtool.exe"), PIN, URL)


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    monkeypatch.setenv("SystemRoot", "Windows")
    monkeypatch.setattr(signing, "checked", recorded.append)
    monkeypatch.setattr(build, "checked", recorded.append)
    return recorded


@pytest.mark.parametrize("pin", [signing.TEST_CERT, "", "A" * 39, "Z" * 40, "';"])
def test_reject_test_or_malformed_identity(pin):
    with pytest.raises(signing.SigningError):
        signing.ProductionSigner(Path("sdk"), pin, URL)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "file:///local",
        "http://tsa.example.org",
        URL + "?key=secret",
        "https://user:password@tsa.example.org",
        URL + "\n",
        URL + " &other",
    ],
)
def test_reject_unsafe_timestamp_url(url):
    with pytest.raises(signing.SigningError):
        signing.ProductionSigner(Path("sdk"), PIN, url)


@pytest.mark.parametrize("code", [1, 2])
def test_signtool_warning_or_error_fails_privately(monkeypatch, code):
    monkeypatch.setattr(
        signing.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=code)
    )
    with pytest.raises(signing.SigningError) as caught:
        signing.checked(["tool", "private"])
    assert "private" not in str(caught.value)


def test_callback_checks_temporary_uninstaller(policy, calls, monkeypatch, tmp_path):
    tmp_path = tmp_path / build.VERSION
    tmp_path.mkdir()
    monkeypatch.setenv("CARGO_TARGET_DIR", str(tmp_path))
    scratch = tmp_path / "nsis-temp"
    scratch.mkdir()
    path = scratch / "nstA123.tmp"
    path.write_bytes(b"MZfixture")
    callback = policy.callback()["args"][3:-1]
    assert signing.main([*callback, str(path)]) == 0
    assert PIN in calls[0][-1] and "HasPrivateKey" in calls[0][-1]
    assert calls[1][1:] == [
        "sign",
        "/sha1",
        PIN,
        "/fd",
        "SHA256",
        "/tr",
        URL,
        "/td",
        "SHA256",
        "/q",
        str(path),
    ]
    assert calls[2][1:] == ["verify", "/pa", "/all", "/tw", "/sha1", PIN, "/q", str(path)]
    assert (tmp_path / "uninstaller.verified").exists()


def test_callback_refuses_unrelated_files_and_failed_verification(policy, monkeypatch, tmp_path):
    target = tmp_path / build.VERSION
    scratch = target / "nsis-temp"
    scratch.mkdir(parents=True)
    monkeypatch.setenv("CARGO_TARGET_DIR", str(target))
    monkeypatch.setenv("SystemRoot", "Windows")
    attempted = []

    def reject_verification(command):
        attempted.append(command[1])
        if command[1] == "verify":
            raise signing.SigningError("private")

    monkeypatch.setattr(signing, "checked", reject_verification)
    args = policy.callback()["args"][3:-1]
    for path in [
        tmp_path / "other.exe",
        target / "other.exe",
        target / "System.dll",
        target / "nst123.tmp",
        scratch / "other.tmp",
        scratch / "nst123.tmp",
    ]:
        path.write_bytes(b"MZfixture")
        assert signing.main([*args, str(path)]) == 1
    assert attempted == ["-NoProfile", "sign", "verify"]
    assert not (target / "uninstaller.verified").exists()


def test_private_copies_and_executable_header_required(policy, tmp_path, calls):
    path = tmp_path / "module.dll"
    path.write_bytes(b"bad")
    with pytest.raises(signing.SigningError):
        policy.sign(path)
    path.write_bytes(b"MZfixture")
    (tmp_path / "alias.dll").hardlink_to(path)
    with pytest.raises(signing.SigningError):
        policy.sign(path)
    assert not calls


@pytest.mark.skipif(sys.platform != "win32", reason="Windows builder")
def test_plan_and_invalid_production_options_have_no_effects(monkeypatch, capsys):
    def fail(*args, **kwargs):
        pytest.fail("Unexpected signing, staging, or store access")

    monkeypatch.setattr(build, "signtool", lambda: Path("sdk"))
    for name in ("certificate", "stage_app", "run", "tool_env"):
        monkeypatch.setattr(build, name, fail)
    monkeypatch.setattr(signing, "checked", fail)
    assert build.main(["--plan-production", *ARGS]) == 0
    for args in [
        ARGS,
        ["--sign-production"],
        ["--sign-production", *ARGS, "--allow-dirty"],
        ["--sign-production", *ARGS, "--version", "98.98.98"],
    ]:
        assert build.main(args) == 1
    with pytest.raises(SystemExit):
        build.main(["--sign", *ARGS])
    output = capsys.readouterr()
    assert "Offline plan only" in output.out
    assert URL not in output.out + output.err


@pytest.mark.skipif(sys.platform != "win32", reason="Windows builder")
@pytest.mark.parametrize("block", ["dirty", "target", "stage", "output"])
def test_production_stops_before_store_access(block, calls, monkeypatch, tmp_path):
    monkeypatch.setattr(build, "signtool", lambda: Path("sdk"))
    monkeypatch.setattr(build, "PRODUCTION", tmp_path)
    monkeypatch.setattr(build, "run", lambda cmd: " M file" if block == "dirty" else "")
    monkeypatch.setattr(build, "tool_env", dict)
    if block != "dirty":
        existing = tmp_path / ("" if block == "output" else block) / build.VERSION
        existing.mkdir(parents=True)
        (existing / "keep").touch()
    assert build.main(["--sign-production", *ARGS]) == 1
    assert not calls
    if block != "dirty":
        assert (existing / "keep").is_file()


def test_all_voice_libraries_signed_and_verified(policy, tmp_path, calls):
    packages = tmp_path / "runtime/Lib/site-packages"
    (packages / "numpy.libs").mkdir(parents=True)
    names = [
        "ggml-a.dll",
        "ggml-b.dll",
        "ggml-c.dll",
        "whisper-d.dll",
        "numpy.libs/libscipy_openblas.dll",
    ]
    for name in names:
        (packages / name).write_bytes(b"MZ")
    build.sign_voice_libraries(tmp_path, PIN, policy)
    assert [cmd[1] for cmd in calls] == ["sign", "verify"] * 5
    assert {Path(cmd[-1]) for cmd in calls[::2]} == {packages / name for name in names}
    assert [cmd[-1] for cmd in calls[::2]] == [cmd[-1] for cmd in calls[1::2]]


@pytest.mark.parametrize("missing", [None, "uninstaller", "installer", *signing.PLUGINS])
def test_bundle_requires_verified_uninstaller_and_rechecks_output(
    policy, calls, tmp_path, monkeypatch, missing
):
    stage = tmp_path / "stage"
    target = tmp_path / build.VERSION
    folder = target / "release" / "bundle" / "nsis"
    folder.mkdir(parents=True)
    stage.mkdir()
    exe = target / "release" / "jarvis-desktop.exe"
    exe.write_bytes(b"MZ")
    alias = target / "cargo.exe"
    alias.hardlink_to(exe)
    installer = folder / f"JARVIS_{build.VERSION}_x64-setup.exe"
    installer.write_bytes(b"MZ")
    monkeypatch.setattr(build, "TAURI", tmp_path)
    monkeypatch.setattr(build, "signer", lambda _: PIN)

    def fake(command, *, cwd, env):
        if "bundle" in command:
            cfg = json.loads(Path(command[-1]).read_text())
            assert cfg["bundle"]["windows"]["signCommand"] == policy.callback()
            assert Path(env["TEMP"]) == target / "nsis-temp"
            for role in (*signing.PLUGINS, "uninstaller", "installer"):
                if role != missing:
                    (target / f"{role}.verified").touch()

    monkeypatch.setattr(build, "run", fake)
    args = (stage, build.VERSION, PIN, {"CARGO_TARGET_DIR": str(target)}, policy)
    if missing is None:
        assert build.bundle(*args) == installer
        assert calls[-2:] == [policy.verify_args(exe), policy.verify_args(installer)]
    else:
        with pytest.raises(signing.SigningError, match=missing):
            build.bundle(*args)
    assert not alias.samefile(exe)
    assert not (stage.parent / "stage-tauri.json").exists()


def test_exact_callback_routes_and_duplicates(tmp_path, monkeypatch, policy, calls):
    target = tmp_path / build.VERSION
    monkeypatch.setenv("CARGO_TARGET_DIR", str(target))
    args = policy.callback()["args"][3:-1]
    for relative in [
        "release/jarvis-desktop.exe",
        f"release/bundle/nsis/JARVIS_{build.VERSION}_x64-setup.exe",
        *[signing.PLUGIN_DIR / plugin for plugin in signing.PLUGINS],
        "nsis-temp/nst111.tmp",
    ]:
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ")
        assert signing.main([*args, str(path)]) == 0
        assert signing.main([*args, str(path)]) == 1
    signing.require_callbacks(target)
    assert len(calls) == 8 * 3


def test_recorder_isolated_from_real_signing(tmp_path, monkeypatch):
    target = tmp_path / build.VERSION
    monkeypatch.setenv("CARGO_TARGET_DIR", str(target))
    monkeypatch.setenv("SystemRoot", "Windows")
    path = target / "release/bundle/nsis/JARVIS_0.0.0_x64-setup.exe"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"MZ")
    args = ["--sign-bundle-file", "unused.exe", check_signing.PIN, check_signing.URL]
    assert check_signing.record([*args, str(path)]) == 1
    installer = path.rename(path.with_name(f"JARVIS_{build.VERSION}_x64-setup.exe"))
    assert check_signing.record([*args, str(installer)]) == 0
    assert check_signing.record([args[0], "signtool.exe", *args[2:], str(installer)]) == 2


def test_missing_nsis_cache_stops_before_bundling(tmp_path):
    with pytest.raises(signing.SigningError, match="cached NSIS"):
        check_signing.check_cache(tmp_path)
