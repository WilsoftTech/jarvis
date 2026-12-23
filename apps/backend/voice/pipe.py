"""One desktop voice session over private pipes. Started only by the desktop assistant.

stdin carries one request line, then stays open. Closing it cancels the turn, which kills
the speech child and releases the microphone. stdout carries short lines, one event each:

    stage opening | wake | listening | transcribing | looking | speaking
    task <request>          a spoken app task for the host to plan and show for click approval
    level <0..100>          device level while capturing
    heard <preview>         temporary display only, never a question
    question <transcript>   a dictated question for the operator to edit and review
    reply <text>            a local answer, also spoken
    notice <text>           why the turn ended without a result

`direct` asks for one utterance. `wake` requires a wake phrase first. Legacy `listen`
uses the wake filter without sending levels or previews. `direct`, `wake` and `handsfree`
accept a provider/model route when the operator chose a hosted model for voice.
With the optional local Whisper model installed, the wake phrase and the utterance are each
held in memory and transcribed offline after the microphone closes (`transcribing`).
Otherwise Windows speech recognizes both.
`speak <text>` reads a reply aloud. `fixture <utterance>` and `render <text>` use generated
audio and memory output instead of devices, for checks only. Only direct, wake and explicitly enabled hands-free turns
may send recognized questions to the chosen text-only model. No action dispatch.
"""

import asyncio
import string
import sys
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import Thread
from typing import BinaryIO, Protocol

from .. import emergency, eyes
from ..hands.registry import AppsUnavailable
from ..hands.registry import load as load_registry
from ..hands.spoken import task_request
from . import whisper
from .session import WAKE_CONFIDENCE, Conversation, asks_local_time, recognized, reply
from .windows import SpeechError, operate

REQUEST_BYTES = 2048
QUESTION_CHARS = 1024
SPOKEN_CHARS = 320
WAKE = {"jarvis", "hey jarvis"}
COMMANDS = {"hello", "what is the date", "help", "cancel"}
# Answered here because a small model invents abilities.
ABOUT = {"what can you do", "what can you do for me", "what can i ask you", "how can you help me"}
NO_SPEECH = "No speech detected. Check the input volume and speak after the mic prompt."
# Within the host's looking deadline. Capture is about 3 seconds of this.
LOOK_SECONDS = 110
TASK_NOTICE = "Planning that. Approve each step in the panel."
LOOK_FAILED = (
    "I couldn't look at that window. Bring it to the front, or check Ollama, and try again."
)


class Dictate(Protocol):
    def __call__(
        self,
        listening: Callable[[], None],
        transcribing: Callable[[], None],
        *,
        wake: bool = False,
        on_level: Callable[[int], None] | None = None,
    ) -> Awaitable[dict]: ...


class Speech(Protocol):
    def __call__(
        self,
        mode: str,
        ready: Callable[[], None],
        *,
        text: str = "",
        fixture: str | None = None,
        on_level: Callable[[int], None] | None = None,
    ) -> Awaitable[dict]: ...


def clean(text: str, limit: int) -> str:
    """One line of printable text, whitespace collapsed, cut to limit characters."""
    kept = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in text)
    return " ".join(kept.split())[:limit].rstrip()


def command_of(heard: str) -> str:
    """The fixed command a dictated phrase names, or an empty string."""
    if asks_local_time(heard):
        return "what time is it"
    words = heard.casefold().strip(string.punctuation + " ").replace(",", "")
    if words in ABOUT:
        return "what can you do"
    return words if words in COMMANDS else ""


def registered_apps() -> dict:
    """The operator's registered apps, or none when the registry is missing or invalid."""
    try:
        return load_registry()
    except AppsUnavailable:
        return {}


def spoken(generated: str) -> str:
    """One printable line within both the speaker and host byte limits."""
    # Hosted models may ignore the plain-speech request. Never read their marks aloud.
    # Two extra characters: a cut that lands on a space loses it and would look complete.
    answer = clean(generated.replace("**", "").replace("`", ""), SPOKEN_CHARS + 2)
    if not answer:
        raise SpeechError
    if len(answer) > SPOKEN_CHARS or len(answer.encode()) > 1024:
        prefix = answer[: SPOKEN_CHARS - 1].encode()[:1021].decode(errors="ignore")
        # Prefer to stop after a whole sentence unless that drops most of the answer.
        whole = max(prefix.rfind(mark) for mark in (". ", "! ", "? "))
        if whole >= SPOKEN_CHARS // 3:
            return prefix[: whole + 1]
        answer = (prefix.rpartition(" ")[0] or prefix) + "…"
    return answer


def parse(line: bytes) -> tuple[str, str]:
    if not line.endswith(b"\n") or len(line) > REQUEST_BYTES:
        raise ValueError
    kind, _, text = line[:-1].decode("utf-8").partition(" ")
    if kind in {"listen", "direct", "wake", "handsfree"} and not text:
        return kind, ""
    if kind in {"direct", "wake", "handsfree"}:
        from ..cloud import destination

        destination(text)
        return kind, text
    if kind in {"speak", "render", "fixture"} and text and text.isprintable():
        return kind, text
    raise ValueError


async def turn(
    kind: str,
    text: str,
    emit: Callable[[str, str], None],
    speech: Speech,
    dictate: Dictate | None = None,
    *,
    model: Callable[[str], Awaitable[str]] | None = None,
    look: Callable[[str], Awaitable[str]] = eyes.look,
    apps: Callable[[], dict] | None = None,
) -> None:
    if kind in {"speak", "render"}:
        words = clean(text, SPOKEN_CHARS)
        if not words:
            raise ValueError
        result = await speech(kind, lambda: emit("stage", "speaking"), text=words)
        if result.get("done") is not True:
            raise SpeechError
        return
    model = model or Conversation()
    fixture = text if kind == "fixture" else None
    interactive = kind in {"direct", "wake", "handsfree"}
    local = fixture is None and dictate is not None

    processing_started = None

    def processing() -> None:
        nonlocal processing_started
        processing_started = asyncio.get_running_loop().time()
        emit("stage", "transcribing")

    def level(value: int) -> None:
        emit("level", str(value))

    def preview(result: dict) -> None:
        words = clean(recognized(result, 0), 96)
        if interactive and words:
            emit("heard", words)

    async def capture(waking: bool) -> dict:
        emit("stage", "opening")

        def ready() -> None:
            emit("stage", "wake" if waking else "listening")

        options = {"on_level": level} if interactive else {}
        if local and dictate is not None:
            return await dictate(ready, processing, wake=waking, **options)
        sample = "Hey Jarvis" if waking and fixture is not None else fixture
        return await speech("wake" if waking else "dictate", ready, fixture=sample, **options)

    rest = ""
    if kind not in {"direct", "handsfree"}:
        wake = await capture(True)
        if wake.get("no_speech") is True:
            emit("notice", NO_SPEECH)
            return
        if local:
            woken, rest = whisper.split_wake(recognized(wake, whisper.WAKE_CONFIDENCE))
            if not recognized(wake, whisper.CONFIDENCE):
                rest = ""
        else:
            woken = recognized(wake, WAKE_CONFIDENCE).casefold() in WAKE
        if not woken:
            preview(wake)
            emit(
                "notice",
                "Say Hey Jarvis after the prompt or turn off the wake phrase."
                if interactive
                else "Wake phrase not recognized.",
            )
            return
    if rest:
        result, threshold = {"text": rest, "confidence": 1}, 1
    else:
        result = await capture(False)
        if result.get("no_speech") is True:
            emit("notice", NO_SPEECH)
            return
        threshold = whisper.CONFIDENCE if local else 0.5
    heard = clean(recognized(result, threshold), QUESTION_CHARS)
    if not heard:
        preview(result)
        emit("notice", "Nothing clear was heard.")
        return
    command = command_of(heard)
    if kind == "handsfree" and heard.casefold().strip(string.punctuation + " ") == "stop listening":
        emit("notice", "Hands-free is off.")
        return
    if command == "cancel":
        emit("notice", "Cancelled.")
        return
    question = eyes.asks_to_look(heard) if interactive and not command else None
    request = (
        task_request(heard, (apps or registered_apps)())
        if interactive and not command and question is None
        else None
    )
    mode = "speak" if fixture is None else "render"
    if request is not None:
        # The host plans it and shows each step for a click. Speech never approves.
        emit("task", request)
        await turn(mode, TASK_NOTICE, emit, speech)
        return
    if command:
        answer = reply(command, datetime.now())
    elif question is not None:
        # Vision is slow on a CPU, so say so first. The host allows the looking stage longer.
        await turn(mode, eyes.NOTICE, emit, speech)
        emit("stage", "looking")
        try:
            async with asyncio.timeout(LOOK_SECONDS):
                answer = spoken(await look(question))
        except (eyes.LookUnavailable, SpeechError, TimeoutError):
            emit("notice", LOOK_FAILED)
            return
    elif interactive:
        # The desktop job bounds the whole mic-off processing stage to 30 seconds.
        if processing_started is None:
            processing()
        try:
            async with asyncio.timeout_at(processing_started + 27):
                answer = spoken(await model(heard))
        except (SpeechError, TimeoutError):
            emit("notice", getattr(model, "failure", Conversation().failure))
            return
    else:
        emit("question", heard)
        return
    preview(result)
    emit("reply", answer)
    played = await speech(mode, lambda: emit("stage", "speaking"), text=answer)
    if played.get("done") is not True:
        raise SpeechError


@asynccontextmanager
async def warming(model: Callable[[str], Awaitable[str]]) -> AsyncIterator[None]:
    """Load a local model while the question is still being spoken."""
    load = getattr(model, "warm", None)
    task = asyncio.ensure_future(load()) if load else None
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def handsfree(
    emit: Callable[[str, str], None],
    speech: Speech,
    dictate: Dictate | None,
    model: Callable[[str], Awaitable[str]],
) -> None:
    """A grammar-only wake read followed by one prompted turn. No transcript events."""
    notice = ""

    def forward(event: str, value: str) -> None:
        nonlocal notice
        if event in {"stage", "task", "level"}:
            emit(event, value)
        elif event == "notice":
            notice = value

    while True:
        emit("stage", "opening")
        wake = await speech(
            "standby",
            lambda: emit("stage", "wake"),
            on_level=lambda value: emit("level", str(value)),
        )
        if recognized(wake, WAKE_CONFIDENCE).casefold() != "hey jarvis":
            raise SpeechError
        # The wake recognizer has closed its input before the prompt plays.
        async with warming(model):
            await turn("speak", "Yes?", emit, speech)
            notice = ""
            await turn("handsfree", "", forward, speech, dictate, model=model)
        if notice == "Hands-free is off.":
            await turn("speak", notice, emit, speech)
            return
        if notice and notice != "Cancelled.":
            await turn("speak", notice, emit, speech)


async def serve(
    source: BinaryIO,
    sink: BinaryIO,
    speech: Speech = operate,
    flag: Path | None = None,
    dictate: Dictate | None = None,
    *,
    select_engine: bool = False,
    model: Callable[[str], Awaitable[str]] | None = None,
) -> None:
    """Run one request. Known capture failures produce only a fixed notice."""
    emergency.require_clear(flag)
    kind, text = parse(source.readline(REQUEST_BYTES))
    if kind in {"direct", "wake", "handsfree"}:
        model, text = model or Conversation(text), ""
    # On Windows the first NumPy DLL load can stall while another thread
    # blocks on stdin. Import before the watcher, then hash under cancellation.
    use_whisper = (
        select_engine
        and kind in {"listen", "direct", "wake", "handsfree"}
        and whisper.load_runtime()
    )

    def emit(event: str, value: str) -> None:
        sink.write(f"{event} {value}\n".encode())
        sink.flush()

    loop = asyncio.get_running_loop()

    async def execute() -> None:
        engine = dictate
        if use_whisper and await asyncio.to_thread(whisper.installed):
            engine = whisper.dictate
        try:
            if kind == "handsfree":
                await handsfree(emit, speech, engine, model or Conversation())
            elif kind in {"direct", "wake"}:
                async with warming(model):
                    await turn(kind, text, emit, speech, engine, model=model)
            else:
                await turn(kind, text, emit, speech, engine, model=model)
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
