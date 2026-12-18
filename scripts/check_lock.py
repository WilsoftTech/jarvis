"""Compatibility entry point for the uv checks. Never sync or install here."""

import argparse
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", action="store_true")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--documents", action="store_true")
    args = parser.parse_args()
    local = ROOT / ".tools" / "bin" / "uv.exe"
    uv = str(local) if local.is_file() else shutil.which("uv")
    if not uv:
        raise SystemExit("uv is required. See README.md.")
    extra = ["--extra", "backend"] if args.backend else []
    if args.browser:
        extra.extend(["--extra", "browser"])
    if args.documents:
        extra.extend(["--extra", "documents"])
    for command in (
        ["lock", "--check"],
        ["sync", "--locked", "--check", "--inexact", *extra],
        ["pip", "check"],
    ):
        result = subprocess.run([uv, "--offline", *command], cwd=ROOT, check=False)
        if result.returncode:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
