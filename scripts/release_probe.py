"""Offline Sandbox probes, executed by the installed interpreter with its isolated ._pth."""

import asyncio
import io
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import threading
import traceback
from array import array
from contextlib import aclosing, closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from apps.backend.core.config import CODE_ROOT, HOME
from apps.backend.voice import pipe, whisper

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


def quiet_chunks(pcm: bytes) -> list[tuple[float, bytes]]:
    """Pad the synthetic utterance and lower its peak buffer RMS to 240."""
    frame = whisper.CHUNK * 2
    pcm += bytes(-len(pcm) % frame)
    blocks = [pcm[i : i + frame] for i in range(0, len(pcm), frame)]
    peak = max((whisper.level(memoryview(b).cast("h")) for b in blocks), default=0)
    if not peak:
        raise ValueError("Empty synthetic input")
    result = [(0.0, bytes(frame))] * whisper.PREROLL_CHUNKS
    for block in blocks:
        samples = array("h", (round(v * 240 / peak) for v in memoryview(block).cast("h")))
        result.append((whisper.level(memoryview(samples)), samples.tobytes()))
    return result + [(0.0, bytes(frame))] * whisper.SILENCE_CHUNKS


async def synthetic_listen(
    chunks: list[tuple[float, bytes]], *, request: bytes = b"listen\n"
) -> list[bytes]:
    """Run the installed worker with a synthetic cancellation stream and no device access."""

    @contextmanager
    def capture(stop):
        def stream():
            stop.wait(0.1)  # One microphone buffer period before delivery or disconnect.
            if not chunks:
                raise whisper.CaptureInterrupted
            yield from chunks

        yield stream()

    async def forbidden(*args, **kwargs):
        raise RuntimeError("Unexpected speech fallback or playback")

    finished = threading.Event()

    class Request(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            finished.wait(45)
            return b""

    sink = io.BytesIO()
    with patch.object(whisper, "microphone", capture):
        try:
            await pipe.serve(Request(request), sink, forbidden, select_engine=True, model=forbidden)
        finally:
            finished.set()
    return sink.getvalue().splitlines()


def recovery() -> None:
    interrupted = asyncio.run(synthetic_listen([]))
    if interrupted != [
        b"stage opening",
        b"stage wake",
        b"notice Microphone input stopped. Check the connection and press Talk again.",
    ]:
        raise RuntimeError("Unexpected disconnect response")
    phrase = SYNTHESIS.replace("How many", "Hey Jarvis, how many")
    pcm = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", phrase], timeout=30
    )
    events = asyncio.run(synthetic_listen(quiet_chunks(pcm)))
    if events[:-1] != [b"stage opening", b"stage wake", b"stage transcribing"] or (
        not events[-1].startswith(b"question ")
        or not {b"days", b"week"} <= set(events[-1].lower().rstrip(b"?.").split())
    ):
        raise RuntimeError("Quiet draft missing after restart")


def control_loss() -> None:
    """Interrupt an active synthetic read through the installed cancellation watcher."""
    listening = threading.Event()
    released = threading.Event()
    sink = io.BytesIO()

    class Request(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            if not listening.wait(5):
                return b""
            raise BrokenPipeError

    async def capture(ready, transcribing, *, wake=False):
        ready()
        listening.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    async def exercise() -> None:
        work = pipe.serve(Request(b"listen\n"), sink, dictate=capture)
        try:
            await asyncio.wait_for(work, 10)
        except asyncio.CancelledError:
            if released.is_set() and sink.getvalue() == b"stage opening\nstage wake\n":
                return
        raise RuntimeError("Control loss did not cancel a listening turn")

    asyncio.run(exercise())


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


def memory() -> None:
    """Exercise the native prefilter, scalar cutoff and final partial batch."""
    import numpy as np

    from apps.backend.memory.store import VECTOR_DIMS, _scores

    target = [1.0] + [0.0] * (VECTOR_DIMS - 1)
    misses = np.roll(np.asarray(target, dtype=np.float32), 1).tobytes()
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE samples (vector BLOB)")
        db.executemany("INSERT INTO samples VALUES (?)", [(misses,)] * 512)
        db.execute("INSERT INTO samples VALUES (?)", (array("f", target).tobytes(),))
        rows = db.execute("SELECT rowid, vector FROM samples ORDER BY rowid")
        if _scores(rows, target, 1.0) != {513: 1.0}:
            raise RuntimeError("Unexpected search ranking")


def geometry() -> None:
    """Start the installed worker and request two independent samples."""
    from apps.backend.realtime.sources import layouts

    async def check() -> None:
        async with aclosing(layouts()) as stream:
            for _ in range(2):
                if sum(item["primary"] for item in await anext(stream)) != 1:
                    raise RuntimeError("Expected one primary display")

    asyncio.run(check())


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
        probes = {
            "voice": voice,
            "recovery": recovery,
            "control_loss": control_loss,
            "decline": decline_control,
            "registry": registry,
            "memory": memory,
            "geometry": geometry,
        }
        probes[sys.argv[1]]()
    except Exception as exc:  # noqa: BLE001 - suppress paths and fixture content on failure
        frames = traceback.extract_tb(exc.__traceback__)
        locations = " ".join(f"{frame.name}@{frame.lineno}" for frame in frames)
        raise SystemExit(f"{type(exc).__name__} {locations}") from None
