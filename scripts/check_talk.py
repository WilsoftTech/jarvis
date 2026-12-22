"""Guide a human through Talk checks without opening the microphone or launching JARVIS."""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.backend.core.config import BUNDLE_ID
from apps.backend.voice import whisper
from scripts import check_payload, review_release

VERSION = "1.1.2"
DESKTOP = "jarvis-desktop.exe"
RELEASE_PAIR = "1.1.3"
DRAFT_RELEASE = "1.1.4"
QUESTION = 'Press Talk. At the wake prompt say "Hey Jarvis, how many days are in a week?"'
STEPS = {
    "normal": f"{QUESTION} Check the mic turns off before transcription. Check and discard "
    "the correct unsent draft.",
    "quiet": f"In a quiet voice, repeat the test. {QUESTION} Check and discard the unsent draft.",
    "disconnect": "Press Talk. Unplug the active microphone at the wake prompt. Expect a "
    "notice, no draft and no automatic restart.",
    "reconnect": "Reconnect the microphone and wait for Windows to select it. Check capture "
    f"stays off. {QUESTION} Check and discard the correct unsent draft.",
    "speaker": 'Enable speakers. Press Talk and say "Hey Jarvis, what time is it?" at the '
    "wake prompt. Listen for the correct local time.",
    "mute": "Press Talk again. Mute at the wake prompt. Check the microphone turns off "
    "and no draft appears.",
}


DRAFT_STEPS = {
    "keep_draft": f'Type "Draft one". {QUESTION} Confirm both texts are visible and Review, '
    'Do and Talk are disabled. Edit the box to "Draft two", choose Keep draft and confirm '
    'only "Draft two" remains, unsent. Clear the box.',
    "use_dictation": f'Type "Draft one". {QUESTION} Choose Use dictation. Confirm the '
    "dictated question replaces the draft without opening a review or starting a task. "
    "Clear the box.",
}


def directory(path: Path) -> Path:
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise ValueError
    return path


class CheckBlocked(Exception):
    """Only fixed, path-free messages are safe to display."""


def verify_file(path: Path, expected: str, label: str) -> None:
    if path.is_symlink() or not path.is_file() or review_release.digest(path) != expected:
        raise CheckBlocked(f"{label} missing or different from the selected release.")


def verify(installed: bool, version: str = VERSION) -> dict:
    # This pair records both versions before and after Tauri selects the NSIS bundle type.
    pair = DRAFT_RELEASE if version == DRAFT_RELEASE else RELEASE_PAIR
    pins = review_release.candidate_pins(pair)["artifacts"][version]
    desktop_hash = pins["installed_desktop" if installed else "desktop"]
    if installed:
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        if not base.is_absolute() or base.drive.startswith("\\\\"):
            raise ValueError
        root = directory(base) / "JARVIS"
        if not root.is_dir():
            raise CheckBlocked("No JARVIS installation in this Windows account.")
        directory(root)
        desktop = root / DESKTOP
        home = base / BUNDLE_ID
    else:
        root = review_release.RELEASE / "stage" / version
        desktop = review_release.RELEASE / version / DESKTOP
        if version == VERSION and not desktop.exists():
            desktop = review_release.ROOT / "apps/desktop/src-tauri/target/release" / DESKTOP
        home = review_release.ROOT
        installer = review_release.RELEASE / version / f"JARVIS_{version}_x64-setup.exe"
        verify_file(installer, pins["installer"], "Installer")
    verify_file(desktop, desktop_hash, "Desktop executable")
    payload = check_payload.check_payload(root, version, pins["manifest"])
    try:
        models = directory(directory(directory(home) / "models") / "whisper")
    except ValueError:
        raise CheckBlocked(
            "Whisper model folder unavailable. See the Phase 29 import steps."
        ) from None
    verify_file(models / whisper.NAME, whisper.SHA256, "Whisper model")
    return {
        **payload,
        "desktop_sha256": desktop_hash,
        "model_sha256": whisper.SHA256,
        "reference_installer_sha256": pins["installer"],
        "production_approved": False,
    }


def collect(version: str = VERSION) -> dict[str, str]:
    print("Open the verified JARVIS installation in your test account. Use only test speech.")
    print("If capture continues unexpectedly, mute or exit JARVIS and quit this check.")
    results = {}
    steps = STEPS | DRAFT_STEPS if version == DRAFT_RELEASE else STEPS
    for key, step in steps.items():
        if key == "reconnect" and results["disconnect"] == "skip":
            results[key] = "skip"
            continue
        print(f"\n{key.upper()}  {step}")
        while True:
            answer = input("Enter pass, fail, skip or quit > ").strip().lower()
            if answer == "quit":
                raise EOFError
            if answer in ("pass", "fail", "skip"):
                results[key] = answer
                break
    return results


def save(report: dict) -> str:
    folder = review_release.ROOT / "build"
    folder.mkdir(exist_ok=True)
    directory(folder)
    now = datetime.now(UTC)
    name = f"talk-{report['version']}-{now:%Y%m%dT%H%M%S%fZ}.json"
    with (folder / name).open("x", encoding="utf-8") as stream:
        json.dump({**report, "recorded_utc": now.isoformat()}, stream, indent=2)
        stream.write("\n")
    return name


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--candidate", choices=(VERSION, RELEASE_PAIR, DRAFT_RELEASE), default=VERSION
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check-build", action="store_true", help="Check local build files only")
    modes.add_argument("--check-installed", action="store_true", help="Check installed files only")
    modes.add_argument(
        "--run", action="store_true", help="Record interactive operator observations"
    )
    args = parser.parse_args(arguments)
    if args.run and not sys.stdin.isatty():
        print("Use an interactive terminal for operator observations.", file=sys.stderr)
        return 2
    try:
        identity = verify(installed=not args.check_build, version=args.candidate)
        if not args.run:
            scope = "Build" if args.check_build else "Installed"
            print(f"{scope} files and model match {args.candidate}. Physical checks were not run.")
            return 0
        results = collect(args.candidate)
        if verify(installed=True, version=args.candidate) != identity:
            raise ValueError
        status = (
            "fail"
            if "fail" in results.values()
            else ("incomplete" if "skip" in results.values() else "pass")
        )
        name = save({**identity, "operator_checks": results, "operator_result": status})
        print(f"Operator result {status}. Saved build/{name}. Independent review still required.")
        return 0 if status == "pass" else 1
    except (KeyboardInterrupt, EOFError):
        print("Stopped. No completed report. Reconnect any unplugged device.", file=sys.stderr)
        return 1
    except CheckBlocked as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, check_payload.release.ReleaseError):
        print(
            "Check blocked. Verify the selected release files, Whisper model and output folder.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
