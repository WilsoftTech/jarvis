"""Check app and runtime files from a trusted checkout without running the payload."""

import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.backend import release
from scripts import review_release as review


def check_payload(root: Path, version: str, manifest_sha256: str) -> dict:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or not re.fullmatch(
        r"[0-9a-f]{64}", manifest_sha256
    ):
        raise ValueError("Invalid expected release")
    for folder in (root, *(root / name for name in release.ROOTS)):
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            raise ValueError("Invalid payload directory")
    manifest = root / "app" / release.RELEASE_MANIFEST
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_nlink != 1:
        raise ValueError("Invalid manifest")
    if review.digest(manifest) != manifest_sha256:
        raise ValueError("Unexpected manifest")
    result = release.verify(root)
    if not result.ok or result.version != version or review.digest(manifest) != manifest_sha256:
        raise ValueError("Payload mismatch")
    return {"version": version, "manifest_sha256": manifest_sha256, "files": result.checked}


def staged(candidate: str = "1.1.1") -> list[dict]:
    pins = review.candidate_pins(candidate)
    review.preflight(review.RELEASE, pins)
    return [
        check_payload(
            review.RELEASE / "stage" / version, version, pins["artifacts"][version]["manifest"]
        )
        for version in (pins["from"], pins["to"])
    ]


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true", help="Check both pinned test releases")
    mode.add_argument("--payload", type=Path, help="Directory containing app and runtime")
    parser.add_argument("--candidate", choices=review.CANDIDATES)
    parser.add_argument("--version")
    parser.add_argument("--manifest-sha256", help="Digest established outside the payload")
    args = parser.parse_args(arguments)
    try:
        if args.staged:
            if args.version is not None or args.manifest_sha256 is not None:
                parser.error("--staged uses the tracked release record")
            results = staged(args.candidate or "1.1.1")
        else:
            if args.candidate:
                parser.error("--candidate requires --staged")
            if not args.version or not args.manifest_sha256:
                parser.error("--payload requires --version and --manifest-sha256")
            results = [check_payload(args.payload, args.version, args.manifest_sha256)]
    except (OSError, ValueError, KeyError, TypeError, RecursionError, release.ReleaseError):
        print(
            "Payload check failed. Check the expected version, hashes and files.", file=sys.stderr
        )
        return 1
    print(
        json.dumps(
            {"payloads": results, "scope": "app and runtime only", "production_approved": False}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
