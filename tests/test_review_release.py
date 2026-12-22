"""Local synthetic review fixtures. No installers, certificates or VM required."""

import json
from copy import deepcopy

import pytest

from scripts import review_release as review


@pytest.fixture
def pins(request):
    return review.candidate_pins(getattr(request, "param", "1.1.1"))


@pytest.fixture
def report(pins):
    evidence = {key: deepcopy(pins[key]) for key in ("from", "to", "signer", "artifacts")}
    evidence.update(
        passed=len(pins["checks"]),
        failed=0,
        checks=[{"name": n, "pass": True, "detail": "private"} for n in pins["checks"]],
    )
    return evidence


@pytest.mark.parametrize("pins", ["1.1.3"], indirect=True)
def test_voice_release_binds_both_desktops_and_control_loss(pins, report):
    previous = review.candidate_pins("1.1.2")["artifacts"]["1.1.2"]
    assert previous.items() <= pins["artifacts"]["1.1.2"].items()
    assert pins["checks"].count("installed control_loss fixture") == 1
    assert pins["checks"].count("installed recovery fixture") == 1
    assert review.review(report, pins)["sandbox_checks_passed"] == 69
    for version, count in (("1.1.2", 2), ("1.1.3", 3)):
        assert pins["checks"].count(f"desktop {version} matches the packaged executable") == count
        assert (
            pins["artifacts"][version]["desktop"] != pins["artifacts"][version]["installed_desktop"]
        )
        for field in ("desktop", "installed_desktop"):
            altered = deepcopy(report)
            altered["artifacts"][version][field] = "0" * 64
            with pytest.raises(ValueError):
                review.review(altered, pins)
    report["checks"] = [
        c for c in report["checks"] if c["name"] != "installed control_loss fixture"
    ]
    with pytest.raises(ValueError):
        review.review(report, pins)


@pytest.mark.parametrize("pins", ["1.1.4"], indirect=True)
def test_draft_candidate_requires_new_evidence_and_exact_rollback(pins, report):
    previous = review.candidate_pins("1.1.3")
    assert pins["artifacts"]["1.1.3"] == previous["artifacts"]["1.1.3"]
    assert review.review(report, pins)["sandbox_checks_passed"] == 71
    for name in (
        "desktop reopens with the imported model",
        "unavailable microphone preserves the unsent draft",
    ):
        changed = deepcopy(report)
        check = next(item for item in changed["checks"] if item["name"] == name)
        check["pass"] = False
        with pytest.raises(ValueError):
            review.review(changed, pins)
    with pytest.raises(ValueError):
        review.review(report, previous)


def test_matching_checks_never_approve_or_copy_guest_text(report, pins):
    report["production_approved"] = True
    summary = review.review(report, pins)
    assert summary["sandbox_checks_passed"] == 62
    assert summary["production_approved"] is False
    assert summary["independent_review"] == "pending"
    assert "private" not in json.dumps(summary)


@pytest.mark.parametrize(
    "field,value",
    [
        ("from", "1.0.0"),
        ("to", "1.1.0"),
        ("signer", "other"),
        ("failed", False),
        ("passed", 62.0),
        ("failed", 1),
        ("checks", []),
        ("artifacts", None),
    ],
)
def test_stale_or_incomplete_evidence_is_refused(report, pins, field, value):
    report[field] = value
    with pytest.raises(ValueError):
        review.review(report, pins)


@pytest.mark.parametrize("field", ["installer", "manifest", "signature"])
@pytest.mark.parametrize("version", ["1.1.0", "1.1.1"])
def test_mismatched_build_or_signature_is_refused(report, pins, version, field):
    report["artifacts"][version][field] = "different"
    with pytest.raises(ValueError):
        review.review(report, pins)


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_forged_totals_cannot_hide_failure(report, pins, value):
    report["checks"][0]["pass"] = value
    with pytest.raises(ValueError):
        review.review(report, pins)


def test_duplicate_check_cannot_replace_a_required_check(report, pins):
    report["checks"][1] = report["checks"][0]
    with pytest.raises(ValueError):
        review.review(report, pins)


@pytest.mark.parametrize("payload", [b'{"failed":1,"failed":0}', b"[]", b" " * 1048577])
def test_invalid_record(tmp_path, payload):
    path = tmp_path / "record"
    path.write_bytes(payload)
    with pytest.raises(ValueError):
        review.read(path)


@pytest.mark.parametrize("pins", review.CANDIDATES, indirect=True)
def test_preflight_rechecks_local_files_and_done_marker(
    tmp_path, monkeypatch, pins, report, capsys
):
    monkeypatch.setattr(review, "RELEASE", tmp_path)
    monkeypatch.setattr(review, "PINS", tmp_path / "1.1.1.json")
    certificate = tmp_path / "jarvis-test-signing.cer"
    certificate.write_bytes(b"fixture")
    pins["certificate"] = review.digest(certificate)
    files = [certificate]
    for version, record in pins["artifacts"].items():
        folder = tmp_path / version
        folder.mkdir()
        if pins["to"] in ("1.1.3", "1.1.4"):
            desktop = folder / "jarvis-desktop.exe"
            desktop.write_bytes(b"desktop")
            record["desktop"] = review.digest(desktop)
            files.append(desktop)
        exe = folder / f"JARVIS_{version}_x64-setup.exe"
        exe.write_text(version)
        manifest = folder / "release.json"
        manifest.write_text("{}")
        record.update(installer=review.digest(exe), manifest=review.digest(manifest))
        sums = folder / "SHA256SUMS.txt"
        sums.write_text(f"{record['installer']}  {exe.name}\n")
        files.extend([exe, manifest, sums])
    (tmp_path / f"{pins['to']}.json").write_text(json.dumps(pins))
    report["artifacts"] = pins["artifacts"]
    (tmp_path / "lifecycle.json").write_text(json.dumps(report), encoding="utf-8-sig")
    args = ["--candidate", pins["to"], "--results", str(tmp_path)]
    assert review.main(["--candidate", pins["to"], "--preflight"]) == 0
    assert review.main(args) == 1
    (tmp_path / "done").touch()
    assert review.main(args) == 0
    for path in files:
        saved = path.read_bytes()
        path.write_bytes(b"altered")
        assert review.main(args) == 1
        path.write_bytes(saved)
    output = capsys.readouterr().out
    assert "private" not in output and str(tmp_path) not in output
