"""Local Whisper dictation: one microphone read held in memory, transcribed offline.

The model is a pinned whisper.cpp file fetched only by `python -m apps.backend.voice.whisper
fetch`. Nothing here downloads at runtime, writes audio or transcripts, or logs what was said.
Without the optional `voice` extra or the verified model, callers keep Windows dictation.
"""

import asyncio
import ctypes
import hashlib
import math
import os
import sys
import threading
import time
import unicodedata
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

from ..core.config import CODE_ROOT
from .windows import SpeechError

REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
NAME = "ggml-small.en-q5_1.bin"
SHA256 = "bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30"
SIZE = 190098681
URL = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/{REVISION}/{NAME}"
MODEL = CODE_ROOT / "models" / "whisper" / NAME

RATE = 16000
CHUNK = RATE // 10  # samples per 100 ms buffer
WAIT_SECONDS = 8  # matches the Windows dictation read
MAX_SECONDS = 15
SILENCE_CHUNKS = 10  # one second of quiet ends the read
PREROLL_CHUNKS = 3
MIN_LEVEL = 400  # RMS of 16-bit samples; quieter sound never counts as speech
# Geometric mean of token probabilities. A heuristic first cutoff, like ADR-009's.
CONFIDENCE = 0.4
# whisper.cpp encodes a 30 s window (1500 frames) by default. Fitting it to the audio plus
# this margin cut a 3 s question from about 9 s to 2 s at nearly full confidence.
CONTEXT_MARGIN = 384


def installed() -> bool:
    """True when the optional package is present and the model has the pinned size."""
    try:
        import pywhispercpp.model  # noqa: F401
    except ImportError:
        return False
    try:
        return MODEL.stat().st_size == SIZE
    except OSError:
        return False


def fetch(
    target: Path = MODEL, url: str = URL, digest: str = SHA256, size: int = SIZE, tries: int = 3
) -> None:
    """Download the pinned model once. Keeps it only when size and SHA-256 match.

    Connection failures are retried, because some networks reset the first connections.
    """
    if target.is_file() and _digest(target) == digest:
        return
    for attempt in range(1, tries + 1):
        try:
            return _download(target, url, digest, size)
        except OSError:
            if attempt == tries:
                raise
            time.sleep(2 * attempt)


def _download(target: Path, url: str, digest: str, size: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    check = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as out:
            while block := response.read(1 << 20):
                check.update(block)
                out.write(block)
                if out.tell() > size:
                    raise SpeechError("Model download is larger than expected")
        if partial.stat().st_size != size or check.hexdigest() != digest:
            raise SpeechError("Model download failed its checksum")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def _digest(path: Path) -> str:
    check = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            check.update(block)
    return check.hexdigest()


def level(samples: memoryview) -> float:
    """Root mean square of 16-bit little-endian samples."""
    if not len(samples):
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def endpoint(levels: Iterator[tuple[float, bytes]], stop: threading.Event) -> bytes:
    """Collect one utterance: wait for speech, then stop after a second of quiet.

    The threshold adapts to the quietest buffer heard so far, so a steady room noise
    does not count as speech. Returns empty bytes when nobody spoke in time.
    """
    floor = math.inf
    kept: list[bytes] = []
    spoken = quiet = 0
    for count, (rms, chunk) in enumerate(levels, start=1):
        if stop.is_set():
            raise asyncio.CancelledError
        floor = min(floor, rms)
        loud = rms >= max(MIN_LEVEL, floor * 3)
        kept.append(chunk)
        if not spoken:
            kept = kept[-PREROLL_CHUNKS - 1 :]
            if loud:
                spoken = 1
            elif count >= WAIT_SECONDS * 10:
                return b""
            continue
        spoken += 1
        quiet = 0 if loud else quiet + 1
        if quiet >= SILENCE_CHUNKS or spoken >= MAX_SECONDS * 10:
            break
    return b"".join(kept)


class _Format(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _Header(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


_DONE, _PREPARED = 0x1, 0x2


@contextmanager
def microphone(stop: threading.Event) -> Iterator[Iterator[tuple[float, bytes]]]:
    """The default capture device as 100 ms buffers, 16 kHz mono, held only in memory."""
    winmm = ctypes.WinDLL("winmm")
    handle = wintypes.HANDLE()
    fmt = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    if winmm.waveInOpen(
        ctypes.byref(handle), wintypes.UINT(0xFFFFFFFF), ctypes.byref(fmt), 0, 0, 0
    ):
        raise SpeechError("No microphone")
    size = ctypes.sizeof(_Header)
    buffers = [ctypes.create_string_buffer(CHUNK * 2) for _ in range(4)]
    headers = [_Header(ctypes.cast(b, ctypes.c_void_p), CHUNK * 2) for b in buffers]
    try:
        for h in headers:
            if winmm.waveInPrepareHeader(handle, ctypes.byref(h), size) or winmm.waveInAddBuffer(
                handle, ctypes.byref(h), size
            ):
                raise SpeechError("Microphone buffer refused")
        if winmm.waveInStart(handle):
            raise SpeechError("Microphone did not start")

        def chunks() -> Iterator[tuple[float, bytes]]:
            index = 0
            while not stop.is_set():
                h = headers[index]
                while not h.dwFlags & _DONE:
                    if stop.is_set():
                        return
                    time.sleep(0.01)
                data = ctypes.string_at(h.lpData, h.dwBytesRecorded)
                h.dwFlags = _PREPARED
                if winmm.waveInAddBuffer(handle, ctypes.byref(h), size):
                    raise SpeechError("Microphone buffer refused")
                index = (index + 1) % len(headers)
                yield level(memoryview(data).cast("h")), data

        yield chunks()
    finally:
        winmm.waveInReset(handle)
        for h in headers:
            winmm.waveInUnprepareHeader(handle, ctypes.byref(h), size)
        winmm.waveInClose(handle)


def context(samples: int) -> int:
    """Encoder frames for this much audio: 50 a second, plus the margin, at most 1500."""
    return min(1500, math.ceil(samples / RATE * 50) + CONTEXT_MARGIN)


def transcript(segments: list) -> dict:
    """Join segments. Confidence is the weakest segment's, so one misheard part fails all."""
    words, scores = [], []
    for segment in segments:
        text = "".join(c for c in segment.text if not unicodedata.category(c).startswith("C"))
        text = " ".join(_without_annotations(text).split())
        if text:
            words.append(text)
            scores.append(segment.probability)
    scores = [s for s in scores if isinstance(s, float) and 0 <= s <= 1]
    if not words or len(scores) != len(words):
        return {"text": "", "confidence": 0}
    return {"text": " ".join(words), "confidence": min(scores)}


def _without_annotations(text: str) -> str:
    """Drop Whisper's bracketed sound labels such as [BLANK_AUDIO] or (music)."""
    out, depth = [], 0
    for c in text:
        if c in "[(":
            depth += 1
        elif c in "])" and depth:
            depth -= 1
        elif not depth:
            out.append(c)
    return "".join(out)


def _load():
    from pywhispercpp.model import Model

    if not installed():
        raise SpeechError("Whisper model missing")
    return Model(
        str(MODEL),
        redirect_whispercpp_logs_to=None,
        n_threads=max(1, min(8, os.cpu_count() or 1)),
        language="en",
        print_progress=False,
        print_realtime=False,
        no_context=True,
    )


async def dictate(listening: Callable[[], None], transcribing: Callable[[], None]) -> dict:
    """One utterance from the default microphone, transcribed by the local model."""
    stop = threading.Event()
    loop = asyncio.get_running_loop()
    model = loop.run_in_executor(None, _load)
    try:

        def read() -> bytes:
            with microphone(stop) as chunks:
                loop.call_soon_threadsafe(listening)
                return endpoint(chunks, stop)

        audio = await asyncio.to_thread(read)
        if not audio:
            return {"text": "", "confidence": 0}
        transcribing()
        whisper = await model

        def run() -> dict:
            import numpy as np

            samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768.0
            segments = whisper.transcribe(
                samples,
                abort_callback=stop.is_set,
                extract_probability=True,
                audio_ctx=context(len(samples)),
            )
            return transcript(segments)

        return await asyncio.to_thread(run)
    finally:
        stop.set()


def main() -> None:
    if sys.argv[1:] != ["fetch"]:
        raise SystemExit("Usage: python -m apps.backend.voice.whisper fetch")
    try:
        fetch()
    except (OSError, SpeechError) as exc:
        raise SystemExit(f"Model fetch failed: {type(exc).__name__}") from None
    print(f"Whisper model ready: models/whisper/{NAME}")


if __name__ == "__main__":
    main()
