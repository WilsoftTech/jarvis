"""Offline checks for the Windows CI entry points. No real installer is run here."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import build_release, ci_installer

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/windows.yml"


def test_windows_workflow_is_read_only_and_pinned():
    source = WORKFLOW.read_text(encoding="utf-8")
    for trigger in ("push", "pull_request", "merge_group", "workflow_dispatch"):
        assert f"\n  {trigger}:" in source
    assert "permissions:\n  contents: read" in source
    assert "persist-credentials: false" in source
    assert "runs-on: windows-2025" in source
    for forbidden in (
        "pull_request_target",
        "secrets.",
        "self-hosted",
        "write-all",
        "upload-artifact",
    ):
        assert forbidden not in source
    actions = re.findall(r"uses:\s+(\S+)", source)
    assert actions and all(re.fullmatch(r"[\w/-]+@[0-9a-f]{40}", item) for item in actions)
    for group in ("Python", "Desktop", "Installer"):
        assert f"./scripts/ci.ps1 -Check {group}" in source
    assert build_release.EMBED.name in source
    assert "smoke_installer.ps1" in source


def test_smoke_build_uses_only_the_expected_resources():
    stage = ci_installer.OUTPUT / "test"
    config = ci_installer.fixture_config(stage)
    assert config["version"] == build_release.VERSION
    assert set(config["bundle"]) == {"resources"}
    resources = config["bundle"]["resources"]
    assert set(resources.values()) == {"app/", "runtime/"}
    for source, destination in resources.items():
        assert (build_release.TAURI / source).resolve() == stage / destination
    assert not ci_installer.OUTPUT.is_relative_to(build_release.OUTPUT)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell runner")
def test_ci_propagates_the_first_native_failure(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / "scripts/ci.ps1", scripts / "ci.ps1")
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            (
                "function global:uv.exe { Write-Output 'called-once'; $global:LASTEXITCODE = 23 }; "
                "& ./scripts/ci.ps1 -Check Python"
            ),
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert result.stdout.count(b"called-once") == 1
    assert b"exit code 23" in result.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell runner")
@pytest.mark.parametrize("hosted", [False, True])
def test_smoke_install_refuses_local_or_populated_profiles(tmp_path, hosted):
    env = dict(
        os.environ,
        USERNAME="developer",
        LOCALAPPDATA=str(tmp_path),
        GITHUB_ACTIONS="true",
        CI_RUNNER_KIND="github-hosted" if hosted else "self-hosted",
    )
    profile = tmp_path / "com.wilsoftlabs.jarvis"
    profile.mkdir()
    private = profile / "private.txt"
    private.write_text("synthetic-private-value")
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts/smoke_installer.ps1"),
            "-Folder",
            str(tmp_path),
        ],
        env=env,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert (b"existing installation" if hosted else b"disposable Windows runner") in result.stderr
    assert b"synthetic-private-value" not in result.stderr + result.stdout
    assert private.read_text() == "synthetic-private-value"
