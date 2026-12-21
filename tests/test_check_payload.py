"""Synthetic checkout-side integrity checks with no installed interpreter."""

import json
from pathlib import Path

import pytest

from scripts import check_payload as check


@pytest.fixture
def payload(tmp_path):
    root = tmp_path / "private-directory"
    (root / "app").mkdir(parents=True)
    (root / "runtime").mkdir()
    (root / "app/private.py").write_text("raise RuntimeError('must never execute')")
    (root / "runtime/python.exe").write_bytes(b"fixture")
    manifest = root / "app/release.json"
    manifest.write_text(json.dumps(check.release.build_manifest(root, version="2.0.0", python="3")))
    return (
        root,
        manifest,
        [
            "--payload",
            str(root),
            "--version",
            "2.0.0",
            "--manifest-sha256",
            check.review.digest(manifest),
        ],
    )


def test_reports_only_counts_and_expected_identity(payload, capsys):
    _, _, args = payload
    assert check.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {
        "payloads": [{"version": "2.0.0", "manifest_sha256": args[-1], "files": 2}],
        "scope": "app and runtime only",
        "production_approved": False,
    }


@pytest.mark.parametrize("damage", ["changed", "extra", "missing", "version", "hash", "malformed"])
def test_blocks_damage_privately(payload, damage, capsys):
    root, manifest, args = payload
    if damage == "changed":
        (root / "runtime/python.exe").write_bytes(b"private")
    elif damage == "extra":
        (root / "app/private-extra.py").touch()
    elif damage == "missing":
        (root / "app/private.py").unlink()
    elif damage == "version":
        args[3] = "2.0.1"
    elif damage == "hash":
        args[-1] = "private"
    else:
        manifest.write_text("private")
        args[-1] = check.review.digest(manifest)
    assert check.main(args) == 1
    result = capsys.readouterr()
    assert not result.out and "private" not in result.err and str(root) not in result.err


def test_matching_rewritten_manifest_is_rejected_before_payload_reads(payload, monkeypatch):
    root, manifest, args = payload
    (root / "runtime/python.exe").write_bytes(b"replacement")
    manifest.write_text(json.dumps(check.release.build_manifest(root, version="2.0.0", python="3")))
    assert check.release.verify(root).ok
    monkeypatch.setattr(check.release, "verify", lambda _: pytest.fail("Unpinned payload read"))
    assert check.main(args) == 1


@pytest.mark.parametrize("name", [".", "app", "runtime"])
def test_rejects_directory_junctions_before_reading(payload, monkeypatch, name):
    root, _, args = payload
    monkeypatch.setattr(Path, "is_junction", lambda path: path == root / name)
    monkeypatch.setattr(check.review, "digest", lambda _: pytest.fail("Redirected read"))
    assert check.main(args) == 1


def test_rejects_linked_manifest(payload):
    root, manifest, args = payload
    (root / "alias").hardlink_to(manifest)
    assert check.main(args) == 1


def test_manifest_rechecked_after_scan(payload, monkeypatch):
    _, manifest, args = payload
    verify = check.release.verify

    def change(root):
        result = verify(root)
        manifest.write_text("{}")
        return result

    monkeypatch.setattr(check.release, "verify", change)
    assert check.main(args) == 1


@pytest.mark.parametrize("args", [["--payload", "."], ["--staged", "--version", "2.0.0"]])
def test_no_implicit_or_overridden_pins(args):
    with pytest.raises(SystemExit) as error:
        check.main(args)
    assert error.value.code == 2


def test_staged_check_never_reports_partial_success(monkeypatch, capsys):
    monkeypatch.setattr(check.review, "preflight", lambda *_: None)
    seen = []

    def verify(root, version, digest):
        seen.append(version)
        if version == "1.1.1":
            raise ValueError("private")
        return {"version": version}

    monkeypatch.setattr(check, "check_payload", verify)
    assert check.main(["--staged"]) == 1
    assert seen == ["1.1.0", "1.1.1"]
    result = capsys.readouterr()
    assert not result.out and "private" not in result.err
