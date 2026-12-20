"""Offline Sandbox probes, executed by the installed interpreter with its isolated ._pth."""

import os
import runpy
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from apps.backend.core.config import CODE_ROOT, HOME
from apps.backend.voice import whisper

SYNTHESIS = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$buffer = New-Object IO.MemoryStream
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, 16, 1)
$s.SetOutputToAudioStream($buffer, $format)
$s.Speak('How many days are there in a week?')
$s.Dispose()
[Console]::OpenStandardOutput().Write($buffer.ToArray(), 0, $buffer.Length)
"""


def voice() -> None:
    import numpy as np

    if not whisper.installed() or not whisper.MODEL.is_relative_to(HOME):
        raise RuntimeError("Model unavailable")
    pcm = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SYNTHESIS], timeout=30
    )
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    segments = whisper._load().transcribe(
        samples, extract_probability=True, **whisper.options(len(samples))
    )
    result = whisper.transcript(segments)
    words = result["text"].casefold()
    if result["confidence"] < whisper.CONFIDENCE or "days" not in words or "week" not in words:
        raise RuntimeError("Synthetic question not recognized")


def registry() -> None:
    # Send the exact binary protocol used by the Rust worker, without console encoding.
    result = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-m", "apps.backend.hands.pipe"],
        input=b"plan open notepad\n",
        capture_output=True,
        check=False,
        timeout=30,
        cwd=CODE_ROOT,
    )
    if result.returncode or not result.stdout.startswith(b"notice No apps are registered"):
        raise RuntimeError("Expected an empty-registry notice")


def control(*, decline: bool = False) -> None:
    from apps.backend.hands.__main__ import from_path

    fixture = runpy.run_path(str(Path(__file__).with_name("test_hands.py")))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        registry = root / "apps.json"
        # Minimal Sandbox images omit Notepad. Use a signed inbox dialog with no document,
        # input, or network side effects. Its fixed-size window supports launch and close.
        system = Path(os.environ["SystemRoot"]) / "System32"
        choices = (("charmap.exe", "Character Map"), ("winver.exe", "About Windows"))
        host = fixture["Host"]()
        try:
            image, title = next((system / n, t) for n, t in choices if (system / n).is_file())
            app = from_path("dialog", str(image), title, "launch,window", host)
            if not decline and host.call("process", pid=os.getpid())["process"]["limited"]:
                raise RuntimeError("The positive control check requires a standard user")
        finally:
            host.close()
        fixture["save"]({"dialog": app}, registry)
        plan = fixture["FixedPlan"](("launch", "dialog", "", ""), ("close", "dialog", "", ""))
        task = fixture["Run"]("open and close the dialog", plan, registry, root / "emergency.stop")
        lines = task.drive(choose=lambda index: not decline)
        results = fixture["results"](lines)
        if decline:
            if results != {1: ("declined", "Not run.")} or any(
                line.startswith("review 2 ") for line in lines
            ):
                raise RuntimeError("Decline did not stop the task")
            return
        statuses = [state for state, _ in results.values()]
        if statuses != ["ok", "ok"] or "closed" not in results[2][1]:
            raise RuntimeError("Dialog task failed")


def decline_control() -> None:
    control(decline=True)


if __name__ == "__main__":
    if (
        os.environ.get("USERNAME") != "WDAGUtilityAccount"
        or not (CODE_ROOT / "release.json").is_file()
    ):
        raise SystemExit("Requires an installed release in Windows Sandbox")
    try:
        {"voice": voice, "decline": decline_control, "registry": registry}[sys.argv[1]]()
    except Exception as exc:  # noqa: BLE001 - suppress paths and fixture content on failure
        frames = traceback.extract_tb(exc.__traceback__)
        locations = " ".join(f"{frame.name}@{frame.lineno}" for frame in frames)
        raise SystemExit(f"{type(exc).__name__} {locations}") from None
