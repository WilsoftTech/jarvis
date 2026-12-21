"""Local synthetic review fixtures. No installers, certificates or VM required."""

import json
from copy import deepcopy

import pytest

from scripts import review_release as review


@pytest.fixture
def pins():
    return review.read(review.PINS)


@pytest.fixture
def report(pins):
    evidence = {key: deepcopy(pins[key]) for key in ("from", "to", "signer", "artifacts")}
    evidence.update(
        passed=len(pins["checks"]),
        failed=0,
        checks=[{"name": n, "pass": True, "detail": "private"} for n in pins["checks"]],
    )
    return evidence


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


def test_preflight_rechecks_local_files_and_done_marker(
    tmp_path, monkeypatch, pins, report, capsys
):
    monkeypatch.setattr(review, "RELEASE", tmp_path)
    monkeypatch.setattr(review, "PINS", tmp_path / "pins.json")
    certificate = tmp_path / "jarvis-test-signing.cer"
    certificate.write_bytes(b"fixture")
    pins["certificate"] = review.digest(certificate)
    files = [certificate]
    for version, record in pins["artifacts"].items():
        folder = tmp_path / version
        folder.mkdir()
        exe = folder / f"JARVIS_{version}_x64-setup.exe"
        exe.write_text(version)
        manifest = folder / "release.json"
        manifest.write_text("{}")
        record.update(installer=review.digest(exe), manifest=review.digest(manifest))
        sums = folder / "SHA256SUMS.txt"
        sums.write_text(f"{record['installer']}  {exe.name}\n")
        files.extend([exe, manifest, sums])
    review.PINS.write_text(json.dumps(pins))
    report["artifacts"] = pins["artifacts"]
    (tmp_path / "lifecycle.json").write_text(json.dumps(report), encoding="utf-8-sig")
    args = ["--results", str(tmp_path)]
    assert review.main(["--preflight"]) == 0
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
