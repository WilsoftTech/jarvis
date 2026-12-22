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
import re
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes
from difflib import SequenceMatcher
from pathlib import Path

from ..core.config import HOME
from .windows import SpeechError

REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
NAME = "ggml-small.en-q5_1.bin"
SHA256 = "bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30"
SIZE = 190098681
URL = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/{REVISION}/{NAME}"
MODEL = HOME / "models" / "whisper" / NAME

RATE = 16000
CHUNK = RATE // 10  # samples per 100 ms buffer
WAIT_SECONDS = 8  # matches the Windows dictation read
MAX_SECONDS = 15
SILENCE_CHUNKS = 10  # one second of quiet ends the read
PREROLL_CHUNKS = 7
STALL_SECONDS = 1.0  # a 100 ms buffer this late means the device stopped (sleep, unplugged)
MIN_SPEECH_CHUNKS = 3  # a click, cough or chime shorter than 0.3 s is not an utterance
MIN_LEVEL = 100  # RMS of 16-bit samples, still subject to the room noise threshold
CONTINUE_LEVEL = 50  # retain quieter syllables once speech has started
# Geometric mean of token probabilities. A heuristic first cutoff, like ADR-009's.
CONFIDENCE = 0.4
# whisper.cpp encodes a 30 s window (1500 frames) by default. Fitting it to the audio plus
# this margin cut a 3 s question from about 9 s to 2 s at nearly full confidence.
CONTEXT_MARGIN = 384
# The wake read ends sooner after quiet.
# Long enough for "Hey Jarvis, what time is it?" said in one breath.
WAKE_SECONDS = 8
WAKE_SILENCE_CHUNKS = 6
# No initial prompt: with one, pywhispercpp turned "Hey Jarvis, what time is it" into "."
# or "-", and an empty prompt did not clear it for the next read on the same model.
# Instead the name match is loose after a greeting. Unprompted, the operator's "Hey Jarvis"
# came back as "Hey Jarvis", "Hey, Davis", "Hey, Yaviz" and "Hey Dennis".
NAME_MATCH = 0.8
NAME_MATCH_AFTER_GREETING = 0.5
WAKE_CONFIDENCE = 0.3
_GREETINGS = {"hey", "hi", "hay", "ok", "okay"}


class InputUnavailable(SpeechError):
    """Windows could not open the default capture device."""


class CaptureInterrupted(SpeechError):
    """An open input stream stopped delivering complete audio."""


def load_runtime() -> bool:
    """Import the optional native runtime without reading the model or using a device."""
    try:
        import pywhispercpp.model  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


def installed() -> bool:
    """True when the optional package is present and the local model matches its pin."""
    if not load_runtime():
        return False
    try:
        return MODEL.stat().st_size == SIZE and _digest(MODEL) == SHA256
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


def _download(target: Path, url: str | Path, digest: str, size: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    check = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        partial = Path(folder) / "model.part"
        stream = (
            url.open("rb") if isinstance(url, Path) else urllib.request.urlopen(url, timeout=60)
        )
        with stream as response, partial.open("wb") as out:
            while block := response.read(1 << 20):
                check.update(block)
                out.write(block)
                if out.tell() > size:
                    raise SpeechError("Model download is larger than expected")
        if partial.stat().st_size != size or check.hexdigest() != digest:
            raise SpeechError("Model download failed its checksum")
        os.replace(partial, target)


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


def endpoint(
    levels: Iterator[tuple[float, bytes]],
    stop: threading.Event,
    limit: int = MAX_SECONDS * 10,
    silence: int = SILENCE_CHUNKS,
) -> bytes:
    """Collect one utterance: wait for speech, then stop after `silence` quiet buffers.

    Estimate a rolling quiet floor before speech, ignoring a single low outlier. Room noise
    does not count as speech, and a short burst followed by quiet is dropped while the
    read keeps waiting. Returns empty bytes when nobody spoke in time.
    """
    background: list[float] = []
    floor = math.inf
    kept: list[bytes] = []
    spoken = quiet = loud_total = 0
    for count, (rms, chunk) in enumerate(levels, start=1):
        if stop.is_set():
            raise asyncio.CancelledError
        if not spoken:
            background = background[-19:] + [rms]
            ordered = sorted(background)
            floor = ordered[1 if len(ordered) >= 4 else 0]
        loud = rms >= max(MIN_LEVEL, floor * 3)
        audible = rms >= max(CONTINUE_LEVEL, floor * 2)
        kept.append(chunk)
        if not spoken:
            kept = kept[-PREROLL_CHUNKS - 1 :]
            if loud:
                spoken = loud_total = 1
            elif count >= WAIT_SECONDS * 10:
                return b""
            continue
        spoken += 1
        loud_total += loud
        ongoing = audible if loud_total >= MIN_SPEECH_CHUNKS else loud
        quiet = 0 if ongoing else quiet + 1
        if quiet >= silence and loud_total < MIN_SPEECH_CHUNKS:
            if count >= WAIT_SECONDS * 10:
                return b""
            spoken = quiet = loud_total = 0
            kept = kept[-PREROLL_CHUNKS - 1 :]
            continue
        if quiet >= silence or spoken >= limit:
            break
    return b"".join(kept) if loud_total >= MIN_SPEECH_CHUNKS else b""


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
    if stop.is_set():
        raise asyncio.CancelledError
    winmm = ctypes.WinDLL("winmm")
    handle = wintypes.HANDLE()
    fmt = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    size = ctypes.sizeof(_Header)
    buffers = [ctypes.create_string_buffer(CHUNK * 2) for _ in range(4)]
    headers = [_Header(ctypes.cast(b, ctypes.c_void_p), CHUNK * 2) for b in buffers]
    prepared: list[_Header] = []
    if winmm.waveInOpen(
        ctypes.byref(handle), wintypes.UINT(0xFFFFFFFF), ctypes.byref(fmt), 0, 0, 0
    ):
        raise InputUnavailable
    try:
        for h in headers:
            if winmm.waveInPrepareHeader(handle, ctypes.byref(h), size):
                raise InputUnavailable
            prepared.append(h)
            if winmm.waveInAddBuffer(handle, ctypes.byref(h), size):
                raise InputUnavailable
        if stop.is_set():
            raise asyncio.CancelledError
        if winmm.waveInStart(handle):
            raise InputUnavailable

        def chunks() -> Iterator[tuple[float, bytes]]:
            index = 0
            while not stop.is_set():
                h = headers[index]
                due = time.monotonic() + STALL_SECONDS
                while not h.dwFlags & _DONE:
                    if stop.is_set():
                        return
                    if time.monotonic() > due:
                        raise CaptureInterrupted
                    time.sleep(0.01)
                if stop.is_set():
                    return
                # A disconnected device can complete buffers without delivering valid PCM.
                # Never read outside the allocation or pass partial frames to the decoder.
                if h.dwBytesRecorded != CHUNK * 2:
                    raise CaptureInterrupted
                data = buffers[index].raw
                h.dwBytesRecorded = 0
                h.dwFlags = _PREPARED
                if winmm.waveInAddBuffer(handle, ctypes.byref(h), size):
                    raise CaptureInterrupted
                index = (index + 1) % len(headers)
                yield level(memoryview(data).cast("h")), data

        yield chunks()
    finally:
        failed = bool(winmm.waveInReset(handle))
        for h in prepared:
            if winmm.waveInUnprepareHeader(handle, ctypes.byref(h), size):
                failed = True
        if (winmm.waveInClose(handle) or failed) and not stop.is_set():
            raise CaptureInterrupted


def context(samples: int) -> int:
    """Encoder frames for this much audio: 50 a second, plus the margin, at most 1500."""
    return min(1500, math.ceil(samples / RATE * 50) + CONTEXT_MARGIN)


def options(samples: int) -> dict:
    """Per-read decoding options."""
    return {"audio_ctx": context(samples)}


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


def split_wake(text: str) -> tuple[bool, str]:
    """Whether the text opens with the name, and whatever was said after it.

    Greetings and repeats lead in ("Hey Jarvis. Hey Jarvis."), near spellings count
    ("Jervis"), and the rest ("what time is it") is returned for the question. Right after
    a greeting, a looser match also counts ("Hey, Yaviz"), since the operator started the turn.
    """
    words = list(re.finditer(r"[^\W\d_]+", text))
    woken, greeted, used = False, False, 0
    for word in words:
        name = word.group().casefold()
        cutoff = NAME_MATCH_AFTER_GREETING if greeted else NAME_MATCH
        if SequenceMatcher(None, name, "jarvis").ratio() >= cutoff:
            woken = True
        elif name in _GREETINGS:
            greeted = True
        else:
            break
        used = word.end()
    if not woken:
        return False, ""
    return True, text[used:].lstrip(" \t,.;:!?-").rstrip()


def _load():
    """A fresh model for each read. A reused one carried state between reads: the same
    question scored 0.76 on a fresh model, 0.92 after a wake read and 0.38 after several."""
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


async def dictate(
    listening: Callable[[], None],
    transcribing: Callable[[], None],
    *,
    wake: bool = False,
    on_level: Callable[[int], None] | None = None,
) -> dict:
    """One utterance from the default microphone, transcribed by the local model.

    With `wake`, the read ends sooner after quiet.
    """
    stop = threading.Event()
    loop = asyncio.get_running_loop()
    model = loop.run_in_executor(None, _load)
    try:

        def read() -> bytes:
            with microphone(stop) as chunks:
                loop.call_soon_threadsafe(listening)

                def metered() -> Iterator[tuple[float, bytes]]:
                    for rms, chunk in chunks:
                        if on_level is not None:
                            # Compress 16-bit RMS so even quiet speech moves the meter.
                            level_percent = min(100, round(100 * math.sqrt(rms / 8192)))
                            loop.call_soon_threadsafe(on_level, level_percent)
                        yield rms, chunk

                if wake:
                    return endpoint(metered(), stop, WAKE_SECONDS * 10, WAKE_SILENCE_CHUNKS)
                return endpoint(metered(), stop)

        # Wall-clock bound as well: the endpoint counts buffers, not time.
        async with asyncio.timeout(WAIT_SECONDS + MAX_SECONDS + 5):
            audio = await asyncio.to_thread(read)
        if not audio:
            return {"text": "", "confidence": 0, "no_speech": True}
        transcribing()
        whisper = await model

        def run() -> dict:
            import numpy as np

            samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768.0
            segments = whisper.transcribe(
                samples,
                abort_callback=stop.is_set,
                extract_probability=True,
                **options(len(samples)),
            )
            return transcript(segments)

        return await asyncio.to_thread(run)
    finally:
        stop.set()
        # A silent or interrupted read can finish before the parallel model load.
        # Consume its error privately instead of logging a future with a local path.
        if model.done() and not model.cancelled():
            model.exception()
        else:
            model.cancel()


def main() -> None:
    args = sys.argv[1:]
    if args == ["status"]:
        if installed():
            print("Whisper ready for wake and dictation.")
            return
        raise SystemExit("Whisper unavailable. Windows speech selected.")
    try:
        if args == ["fetch"]:
            fetch()
        elif len(args) == 2 and args[0] == "import":
            source = Path(args[1])
            if source.drive.startswith("\\\\") or not source.is_file():
                raise SpeechError("Expected a local model file")
            _download(MODEL, source, SHA256, SIZE)
        else:
            raise SystemExit(
                "Usage: python -m apps.backend.voice.whisper fetch | import FILE | status"
            )
    except (OSError, SpeechError) as exc:
        raise SystemExit(f"Model setup failed: {type(exc).__name__}") from None
    print(f"Whisper model ready: models/whisper/{NAME}")


if __name__ == "__main__":
    main()
