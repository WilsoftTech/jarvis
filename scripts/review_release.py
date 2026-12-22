"""Compare local test artifacts and Sandbox evidence to the reviewed candidate pins."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "docs/releases/1.1.1.json"
RELEASE = ROOT / "build/release"
ROLLBACK = {"1.1.1": "1.1.0", "1.1.2": "1.1.1", "1.1.3": "1.1.2", "1.1.4": "1.1.3"}
CANDIDATES = tuple(ROLLBACK)


def unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def read(path: Path) -> dict:
    with path.open("rb") as stream:
        data = stream.read(1_048_577)
    if len(data) > 1_048_576:
        raise ValueError("Oversized record")
    value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    if type(value) is not dict:
        raise ValueError("Invalid record")
    return value


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def candidate_pins(candidate: str) -> dict:
    if candidate not in CANDIDATES:
        raise ValueError("Unknown candidate")
    pins = read(PINS.with_name(f"{candidate}.json") if candidate != "1.1.1" else PINS)
    if pins["to"] != candidate or pins["from"] != ROLLBACK[candidate]:
        raise ValueError("Candidate mismatch")
    return pins


def preflight(folder: Path, pins: dict) -> None:
    if digest(folder / "jarvis-test-signing.cer") != pins["certificate"]:
        raise ValueError("Certificate mismatch")
    pair = (pins["from"], pins["to"])
    if ROLLBACK[pins["to"]] != pins["from"]:
        raise ValueError("Unknown release pair")
    for version in pair:
        expected = pins["artifacts"][version]
        base = folder / version
        if (
            pins["to"] in ("1.1.3", "1.1.4")
            and digest(base / "jarvis-desktop.exe") != expected["desktop"]
        ):
            raise ValueError("Desktop mismatch")
        filename = f"JARVIS_{version}_x64-setup.exe"
        if digest(base / filename) != expected["installer"]:
            raise ValueError("Installer mismatch")
        if digest(base / "release.json") != expected["manifest"]:
            raise ValueError("Manifest mismatch")
        checksum = (base / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
        if checksum != [f"{expected['installer']}  {filename}"]:
            raise ValueError("Checksum mismatch")


def review(report: dict, pins: dict) -> dict:
    for field in ("from", "to", "signer", "artifacts"):
        if report.get(field) != pins[field]:
            raise ValueError("Unmatched evidence")
    expected = pins["checks"]
    checks = report.get("checks")
    if (
        type(checks) is not list
        or len(checks) != len(expected)
        or type(report.get("passed")) is not int
        or report["passed"] != len(expected)
        or type(report.get("failed")) is not int
        or report["failed"] != 0
    ):
        raise ValueError("Incomplete checks")
    for check, name in zip(checks, expected, strict=True):
        if type(check) is not dict or check.get("name") != name or check.get("pass") is not True:
            raise ValueError("Check failed or missing")
    # Never include raw guest details, paths, process output or approval assertions.
    return {
        "candidate": pins["to"],
        "rollback": pins["from"],
        "source": pins["source"],
        "installer_sha256": pins["artifacts"][pins["to"]]["installer"],
        "sandbox_checks_passed": len(expected),
        "signing": "test only",
        "independent_review": "pending",
        "physical_microphone_replacement": "deferred",
        "production_approved": False,
    }


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", choices=CANDIDATES, default="1.1.1")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--results", type=Path, help="Completed Sandbox results directory")
    args = parser.parse_args(arguments)
    try:
        pins = candidate_pins(args.candidate)
        preflight(RELEASE, pins)
        if args.preflight:
            print("Pinned test artifacts match. Sandbox verification still required.")
        else:
            if not (args.results / "done").is_file():
                raise ValueError("Incomplete run")
            print(json.dumps(review(read(args.results / "lifecycle.json"), pins), indent=2))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        print("Review blocked. Check candidate files, signer and complete Sandbox evidence.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
