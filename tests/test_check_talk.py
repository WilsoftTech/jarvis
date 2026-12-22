"""Synthetic operator sessions. No devices, installed apps or user data."""

import io
import json

import pytest

from scripts import check_talk as talk


@pytest.fixture
def installation(tmp_path, monkeypatch, request):
    version = getattr(request, "param", talk.VERSION)
    base = tmp_path / "private-name"
    root = base / "JARVIS"
    app = root / "app"
    app.mkdir(parents=True)
    (root / "runtime").mkdir()
    (root / "runtime/python.exe").write_bytes(b"fake")
    (app / "code.py").write_text("raise RuntimeError")
    manifest = app / "release.json"
    manifest.write_text(
        json.dumps(talk.check_payload.release.build_manifest(root, version=version, python="3"))
    )
    desktop = root / talk.DESKTOP
    desktop.write_bytes(b"desktop")
    model = base / talk.BUNDLE_ID / "models/whisper" / talk.whisper.NAME
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setenv("LOCALAPPDATA", str(base))
    monkeypatch.setattr(talk.review_release, "ROOT", tmp_path)
    monkeypatch.setattr(talk.whisper, "SHA256", talk.review_release.digest(model))
    record = {"manifest": talk.review_release.digest(manifest), "installer": "e" * 64}
    record["installed_desktop"] = talk.review_release.digest(desktop)
    record["desktop"] = "0" * 64
    monkeypatch.setattr(
        talk.review_release, "candidate_pins", lambda pair: {"artifacts": {version: record}}
    )
    monkeypatch.setattr(talk.sys, "stdin", io.StringIO())
    monkeypatch.setattr(talk.sys.stdin, "isatty", lambda: True)
    return desktop, model, manifest, app / "code.py"


def respond(monkeypatch, answers):
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _: next(replies))


@pytest.mark.parametrize("installation", ["1.1.3"], indirect=True)
def test_new_candidate_requires_explicit_version_and_its_desktop(
    installation, tmp_path, monkeypatch
):
    respond(monkeypatch, ["pass"] * 6)
    assert talk.main(["--check-installed"]) == 1
    assert talk.main(["--candidate", "1.1.3", "--run"]) == 0
    (path,) = (tmp_path / "build").glob("talk-1.1.3-*.json")
    report = json.loads(path.read_text())
    assert report["version"] == "1.1.3"
    assert report["desktop_sha256"] == talk.review_release.digest(installation[0])


@pytest.mark.parametrize("index", range(4))
def test_changed_files_block_before_prompts(installation, index, tmp_path, monkeypatch, capsys):
    installation[index].write_bytes(b"private")
    respond(monkeypatch, [])
    assert talk.main(["--run"]) == 1
    assert "private" not in capsys.readouterr().err
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize(
    "answers,status",
    [
        (["private", "PASS"] + ["pass"] * 5, "pass"),
        (["pass", "fail"] + ["pass"] * 4, "fail"),
        (["pass", "pass", "skip", "pass", "pass"], "incomplete"),
        (["skip", "fail", "skip", "pass", "pass"], "fail"),
    ],
)
def test_operator_results(installation, tmp_path, monkeypatch, answers, status):
    respond(monkeypatch, answers)
    assert talk.main(["--run"]) == (0 if status == "pass" else 1)
    (path,) = (tmp_path / "build").glob("talk-*.json")
    text = path.read_text()
    report = json.loads(text)
    assert "private" not in text and str(tmp_path) not in text
    assert report["operator_result"] == status
    assert report["production_approved"] is False
    assert report["reference_installer_sha256"] == "e" * 64
    assert set(report["operator_checks"]) == set(talk.STEPS)
    if report["operator_checks"]["disconnect"] == "skip":
        assert report["operator_checks"]["reconnect"] == "skip"


def test_file_changed_during_session(installation, tmp_path, monkeypatch):
    def change(version):
        installation[0].write_bytes(b"changed")
        return dict.fromkeys(talk.STEPS, "pass")

    monkeypatch.setattr(talk, "collect", change)
    assert talk.main(["--run"]) == 1
    assert not (tmp_path / "build").exists()


def test_no_report_on_check_quit_or_redirect(installation, tmp_path, monkeypatch):
    respond(monkeypatch, ["quit"])
    assert talk.main(["--check-installed"]) == 0
    assert talk.main(["--run"]) == 1
    monkeypatch.setattr(talk.sys.stdin, "isatty", lambda: False)
    assert talk.main(["--run"]) == 2
    assert not (tmp_path / "build").exists()


def test_missing_local_account_is_refused(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert talk.main(["--check-installed"]) == 1


@pytest.mark.parametrize("installation", ["1.1.4"], indirect=True)
@pytest.mark.parametrize(
    "choice,status", [("pass", "pass"), ("skip", "incomplete"), ("fail", "fail")]
)
def test_draft_release_requires_both_choices(installation, tmp_path, monkeypatch, choice, status):
    respond(monkeypatch, ["pass"] * 6 + ["pass", choice])
    assert talk.main(["--candidate", "1.1.4", "--run"]) == (0 if status == "pass" else 1)
    (path,) = (tmp_path / "build").glob("talk-1.1.4-*.json")
    report = json.loads(path.read_text())
    assert report["operator_result"] == status
    assert report["operator_checks"]["use_dictation"] == choice
    assert report["operator_checks"]["keep_draft"] == "pass"
    assert "Draft one" not in path.read_text()
    assert report["production_approved"] is False
