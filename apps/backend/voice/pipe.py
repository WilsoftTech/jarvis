"""One desktop voice turn over private pipes. Started only by the desktop assistant.

stdin carries one request line, then stays open. Closing it cancels the turn, which kills
the speech child and releases the microphone. stdout carries short lines, one event each:

    stage opening | wake | listening | transcribing | speaking
    question <transcript>   a dictated question for the operator to edit and review
    reply <text>            a local command answer, also spoken
    notice <text>           why the turn ended without a result

Requests: `listen` opens the default microphone for one wake phrase and one utterance.
With the optional local Whisper model installed, the wake phrase and the utterance are each
held in memory and transcribed offline after the microphone closes (`transcribing`).
Otherwise Windows speech recognizes both.
`speak <text>` reads a reply aloud. `fixture <utterance>` and `render <text>` use generated
audio and memory output instead of devices, for checks only. Nothing here sends text to a
model, runs an action or writes audio or transcripts anywhere but the parent's pipe.
"""

import asyncio
import string
import sys
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from threading import Thread
from typing import BinaryIO, Protocol

from .. import emergency
from . import whisper
from .session import WAKE_CONFIDENCE, recognized, reply
from .windows import SpeechError, operate

REQUEST_BYTES = 2048
QUESTION_CHARS = 1024
SPOKEN_CHARS = 320
WAKE = {"jarvis", "hey jarvis"}
COMMANDS = {"hello", "what time is it", "what is the date", "help", "cancel"}
NO_SPEECH = "No speech detected. Check the input volume and speak after the mic prompt."


class Dictate(Protocol):
    def __call__(
        self, listening: Callable[[], None], transcribing: Callable[[], None], *, wake: bool = False
    ) -> Awaitable[dict]: ...


class Speech(Protocol):
    def __call__(
        self, mode: str, ready: Callable[[], None], *, text: str = "", fixture: str | None = None
    ) -> Awaitable[dict]: ...


def clean(text: str, limit: int) -> str:
    """One line of printable text, whitespace collapsed, cut to limit characters."""
    kept = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in text)
    return " ".join(kept.split())[:limit].rstrip()


def command_of(heard: str) -> str:
    """The fixed command a dictated phrase names, or an empty string."""
    words = heard.casefold().strip(string.punctuation + " ").replace(",", "")
    return words if words in COMMANDS else ""


def parse(line: bytes) -> tuple[str, str]:
    if not line.endswith(b"\n") or len(line) > REQUEST_BYTES:
        raise ValueError
    kind, _, text = line[:-1].decode("utf-8").partition(" ")
    if kind == "listen" and not text:
        return kind, ""
    if kind in {"speak", "render", "fixture"} and text and text.isprintable():
        return kind, text
    raise ValueError


async def turn(
    kind: str,
    text: str,
    emit: Callable[[str, str], None],
    speech: Speech,
    dictate: Dictate | None = None,
) -> None:
    if kind in {"speak", "render"}:
        words = clean(text, SPOKEN_CHARS)
        if not words:
            raise ValueError
        result = await speech(kind, lambda: emit("stage", "speaking"), text=words)
        if result.get("done") is not True:
            raise SpeechError
        return
    fixture = text if kind == "fixture" else None
    emit("stage", "opening")
    if fixture is None and dictate is not None:
        wake = await dictate(
            lambda: emit("stage", "wake"), lambda: emit("stage", "transcribing"), wake=True
        )
        if wake.get("no_speech") is True:
            emit("notice", NO_SPEECH)
            return
        woken, rest = whisper.split_wake(recognized(wake, whisper.WAKE_CONFIDENCE))
        if not recognized(wake, whisper.CONFIDENCE):
            rest = ""  # Confident enough to wake, not to stand as the question.
    else:
        rest = ""
        wake = await speech(
            "wake", lambda: emit("stage", "wake"), fixture=None if fixture is None else "Hey Jarvis"
        )
        woken = recognized(wake, WAKE_CONFIDENCE).casefold() in WAKE
    if not woken:
        emit("notice", "Wake phrase not recognized.")
        return
    if rest:
        result, threshold = {"text": rest, "confidence": 1}, 1
    elif fixture is None and dictate is not None:
        emit("stage", "opening")
        result = await dictate(
            lambda: emit("stage", "listening"), lambda: emit("stage", "transcribing")
        )
        if result.get("no_speech") is True:
            emit("notice", NO_SPEECH)
            return
        threshold = whisper.CONFIDENCE
    else:
        emit("stage", "opening")
        result = await speech("dictate", lambda: emit("stage", "listening"), fixture=fixture)
        threshold = 0.5
    heard = clean(recognized(result, threshold), QUESTION_CHARS)
    if not heard:
        emit("notice", "Nothing clear was heard.")
        return
    command = command_of(heard)
    if command == "cancel":
        emit("notice", "Cancelled.")
        return
    if not command:
        emit("question", heard)
        return
    answer = reply(command, datetime.now())
    emit("reply", answer)
    mode = "speak" if fixture is None else "render"
    spoken = await speech(mode, lambda: emit("stage", "speaking"), text=answer)
    if spoken.get("done") is not True:
        raise SpeechError


async def serve(
    source: BinaryIO,
    sink: BinaryIO,
    speech: Speech = operate,
    flag: Path | None = None,
    dictate: Dictate | None = None,
    *,
    select_engine: bool = False,
) -> None:
    """Run one request. Known capture failures produce only a fixed notice."""
    emergency.require_clear(flag)
    kind, text = parse(source.readline(REQUEST_BYTES))
    # On Windows the first NumPy DLL load can stall while another thread
    # blocks on stdin. Import before the watcher, then hash under cancellation.
    use_whisper = select_engine and kind == "listen" and whisper.load_runtime()

    def emit(event: str, value: str) -> None:
        sink.write(f"{event} {value}\n".encode())
        sink.flush()

    loop = asyncio.get_running_loop()

    async def execute() -> None:
        engine = dictate
        if use_whisper and await asyncio.to_thread(whisper.installed):
            engine = whisper.dictate
        try:
            await turn(kind, text, emit, speech, engine)
        except whisper.InputUnavailable:
            emit(
                "notice",
                "Can't open the microphone. Check Windows input and microphone permissions.",
            )
        except whisper.CaptureInterrupted:
            emit("notice", "Microphone input stopped. Check the connection and press Talk again.")

    work = asyncio.ensure_future(emergency.guarded(execute(), flag))

    def watch() -> None:
        try:
            source.read(1)
        except (OSError, ValueError):
            # A broken or already closed control pipe ends this turn just like EOF.
            pass
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(work.cancel)
            except RuntimeError:
                return

    Thread(target=watch, daemon=True).start()
    await work


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit(1)
    try:
        asyncio.run(serve(sys.stdin.buffer.raw, sys.stdout.buffer, select_engine=True))
    except (
        asyncio.CancelledError,
        emergency.EmergencyActive,
        SpeechError,
        TimeoutError,
        ValueError,
        OSError,
    ):
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
