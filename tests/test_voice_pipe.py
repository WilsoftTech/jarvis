"""Desktop voice worker protocol. Fake speech only: no devices, Windows children or models."""

import asyncio
import io
import json
import os
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace

import pytest

from apps.backend import emergency
from apps.backend.voice import pipe, whisper, windows
from apps.backend.voice.pipe import clean, command_of, parse, serve, turn
from apps.backend.voice.session import Conversation
from apps.backend.voice.windows import SpeechError


@contextmanager
def request_pipe():
    """Keep the read descriptor alive until the cancellation watcher observes EOF."""
    eof = Event()

    class Reader(io.FileIO):
        def read(self, size: int = -1) -> bytes:
            data = super().read(size)
            if data == b"":
                eof.set()
            return data

    read, write = os.pipe()
    with Reader(read, "rb") as source:
        with os.fdopen(write, "wb", 0) as writer:
            yield source, writer
        assert eof.wait(2), "Voice watcher did not read EOF"


class FakeSpeech:
    def __init__(self, heard="How many days are in a week", wake="Hey Jarvis", confidence=0.9):
        self.heard, self.wake, self.confidence = heard, wake, confidence
        self.calls = []

    async def __call__(self, mode, ready, *, text="", fixture=None):
        self.calls.append((mode, text, fixture))
        ready()
        if mode in {"speak", "render"}:
            return {"done": True}
        phrase = self.wake if mode == "wake" else self.heard
        return {"text": phrase, "confidence": self.confidence}


def run(kind, text, speech):
    events = []
    asyncio.run(turn(kind, text, lambda *e: events.append(e), speech))
    return events


def test_question_is_returned_for_review_and_never_spoken_or_answered():
    speech = FakeSpeech()
    events = run("listen", "", speech)
    assert events == [
        ("stage", "opening"),
        ("stage", "wake"),
        ("stage", "opening"),
        ("stage", "listening"),
        ("question", "How many days are in a week"),
    ]
    assert [c[0] for c in speech.calls] == ["wake", "dictate"]
    assert all(fixture is None for *_, fixture in speech.calls)


@pytest.mark.parametrize("heard", ["What time is it?", "hello.", "Help"])
def test_fixed_commands_are_answered_and_spoken_locally(heard):
    speech = FakeSpeech(heard)
    events = run("listen", "", speech)
    assert events[-2][0] == "reply" and events[-1] == ("stage", "speaking")
    assert speech.calls[-1] == ("speak", events[-2][1], None)


def test_fixture_uses_generated_audio_and_memory_output():
    speech = FakeSpeech("what is the date")
    run("fixture", "what is the date", speech)
    assert [(m, f) for m, _, f in speech.calls] == [
        ("wake", "Hey Jarvis"),
        ("dictate", "what is the date"),
        ("render", None),
    ]


@pytest.mark.parametrize(
    "speech,notice",
    [
        (FakeSpeech(wake="Jarvis please delete"), "Wake phrase not recognized."),
        (FakeSpeech(wake="Jarvis", confidence=0.29), "Wake phrase not recognized."),
        (FakeSpeech(heard="  "), "Nothing clear was heard."),
        (FakeSpeech(heard="Cancel."), "Cancelled."),
    ],
)
def test_turns_without_a_result_end_with_a_notice(speech, notice):
    assert run("listen", "", speech)[-1] == ("notice", notice)
    assert not any(m in {"speak", "render"} for m, *_ in speech.calls)


def test_real_microphone_wake_confidence_opens_the_question_read():
    speech = FakeSpeech(wake="Jarvis", confidence=0.36)
    events = run("listen", "", speech)
    assert [c[0] for c in speech.calls] == ["wake", "dictate"]
    assert ("notice", "Wake phrase not recognized.") not in events


def test_transcripts_and_replies_are_one_bounded_printable_line():
    assert clean("a\nb\tc\x00d\u2028e  f", 1024) == "a b c d e f"
    assert len(clean("word " * 400, 320)) <= 320
    # Recognized text with control characters is refused, never forwarded.
    assert run("listen", "", FakeSpeech(heard="x\r\ny"))[-1] == (
        "notice",
        "Nothing clear was heard.",
    )
    question = run("listen", "", FakeSpeech(heard="tab\u00a0spaced\u2003words"))[-1]
    assert question == ("question", "tab spaced words")
    assert command_of("Please delete my files") == ""
    assert command_of("What time is it?") == "what time is it"


def test_speak_reads_at_most_320_characters_of_a_cleaned_reply():
    speech = FakeSpeech()
    assert run("speak", "Line one\nline two " + "z" * 600, speech) == [("stage", "speaking")]
    mode, text, _ = speech.calls[0]
    assert mode == "speak" and text.startswith("Line one line two") and len(text) <= 320


@pytest.mark.parametrize(
    "line",
    [
        b"listen",
        b"listen now\n",
        b"speak\n",
        b"speak a\x00b\n",
        b"fixture \n",
        b"type hello\n",
        b"\xff\n",
        b"speak " + b"x" * 2100 + b"\n",
    ],
)
def test_invalid_requests_are_refused_before_any_device_opens(line):
    with pytest.raises(ValueError):
        parse(line)


def test_unknown_speech_result_fails_closed():
    class Broken(FakeSpeech):
        async def __call__(self, mode, ready, *, text="", fixture=None):
            ready()
            return {}

    with pytest.raises(SpeechError):
        run("speak", "hello", Broken())


@pytest.mark.parametrize(
    "failure,expected",
    [
        (whisper.InputUnavailable, b"Can't open"),
        (whisper.CaptureInterrupted, b"Microphone input stopped"),
    ],
)
@pytest.mark.parametrize("second_read", [False, True])
def test_capture_failure_returns_one_safe_notice_without_retry(
    tmp_path, failure, expected, second_read
):
    sink = io.BytesIO()
    calls = []

    async def dictate(listening, transcribing, *, wake=False):
        calls.append(wake)
        if second_read and wake:
            return {"text": "Hey Jarvis", "confidence": 1.0}
        raise failure("private device name")

    with request_pipe() as (source, writer):
        writer.write(b"listen\n")
        asyncio.run(serve(source, sink, FakeSpeech(), tmp_path / "stop", dictate))
    lines = sink.getvalue().splitlines()
    assert calls == ([True, False] if second_read else [True])
    assert lines[-1].startswith(b"notice " + expected)
    assert all(line == b"stage opening" for line in lines[:-1])
    assert b"private" not in sink.getvalue()


def test_serve_writes_only_protocol_lines(tmp_path):
    sink = io.BytesIO()
    with request_pipe() as (source, writer):
        writer.write(b"listen\n")
        asyncio.run(serve(source, sink, FakeSpeech(), tmp_path / "emergency.stop"))
    lines = sink.getvalue().decode().splitlines()
    assert lines[-1] == "question How many days are in a week"
    assert all(line.split(" ", 1)[0] in {"stage", "question"} for line in lines)


@pytest.mark.parametrize("failure", [OSError, ValueError])
def test_broken_control_pipe_cancels_capture_privately(tmp_path, failure, capsys):
    listening = Event()
    released = Event()
    sink = io.BytesIO()

    class Broken(io.BytesIO):
        def read(self, size=-1):
            assert listening.wait(2)
            raise failure("private control pipe")

    async def capture(ready, transcribing, *, wake=False):
        ready()
        listening.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    async def exercise():
        source = Broken(b"listen\n")
        work = serve(source, sink, FakeSpeech(), tmp_path / "stop", capture)
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(work, 3)

    asyncio.run(exercise())
    assert released.is_set()
    assert sink.getvalue() == b"stage opening\nstage wake\n"
    assert "private" not in capsys.readouterr().err


def test_closing_stdin_cancels_an_open_microphone(tmp_path):
    async def exercise():
        listening = asyncio.Event()

        class Hang(FakeSpeech):
            async def __call__(self, mode, ready, *, text="", fixture=None):
                ready()
                listening.set()
                await asyncio.Event().wait()

        with request_pipe() as (reader, writer):
            writer.write(b"listen\n")
            work = asyncio.create_task(serve(reader, io.BytesIO(), Hang(), tmp_path / "stop"))
            await asyncio.wait_for(listening.wait(), 2)
            writer.close()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(work, 2)

    asyncio.run(exercise())


def test_the_shared_stop_refuses_and_interrupts_a_turn(tmp_path):
    flag = tmp_path / "emergency.stop"
    emergency.trigger(flag)
    speech = FakeSpeech()
    with pytest.raises(emergency.EmergencyActive):
        asyncio.run(serve(io.BytesIO(b"listen\n"), io.BytesIO(), speech, flag))
    assert not speech.calls
    emergency.clear(flag)

    async def exercise():

        class Hang(FakeSpeech):
            async def __call__(self, mode, ready, *, text="", fixture=None):
                ready()
                emergency.trigger(flag)
                await asyncio.Event().wait()

        with request_pipe() as (reader, writer):
            writer.write(b"listen\n")
            loop = asyncio.get_running_loop()
            start = loop.time()
            with pytest.raises(emergency.EmergencyActive):
                await asyncio.wait_for(serve(reader, io.BytesIO(), Hang(), flag), 2)
            assert loop.time() - start < 0.25

    asyncio.run(exercise())


@pytest.mark.parametrize("request_line", [b"fixture hello\n", b"render hello\n", b"speak hello\n"])
def test_non_capture_requests_never_probe_whisper(monkeypatch, request_line, tmp_path):
    monkeypatch.setattr(whisper, "installed", lambda: pytest.fail("unneeded model access"))
    monkeypatch.setattr(whisper, "load_runtime", lambda: pytest.fail("unneeded runtime load"))
    with request_pipe() as (source, writer):
        writer.write(request_line)
        asyncio.run(
            serve(source, io.BytesIO(), FakeSpeech(), tmp_path / "stop", select_engine=True)
        )


@pytest.mark.parametrize("available", [True, False])
def test_native_import_precedes_blocking_stdin_but_hash_is_guarded(
    tmp_path, monkeypatch, available
):
    events = []
    thread = pipe.Thread

    def watcher(**options):
        events.append("watcher")
        return thread(**options)

    def load():
        events.append("import")
        return available

    def verify():
        events.append("hash")
        return True

    async def capture(*args, **kwargs):
        events.append("capture")
        return {"text": "", "confidence": 0}

    monkeypatch.setattr(pipe, "Thread", watcher)
    monkeypatch.setattr(whisper, "load_runtime", load)
    monkeypatch.setattr(whisper, "installed", verify)
    monkeypatch.setattr(whisper, "dictate", capture)
    speech = FakeSpeech(wake="unrecognized")
    with request_pipe() as (source, writer):
        writer.write(b"listen\n")
        asyncio.run(serve(source, io.BytesIO(), speech, tmp_path / "stop", select_engine=True))
    assert events == ["import", "watcher"] + (["hash", "capture"] if available else [])
    assert bool(speech.calls) is not available


def test_cancel_during_model_check_never_starts_capture(monkeypatch, tmp_path):
    async def exercise():
        loop = asyncio.get_running_loop()
        started, release = asyncio.Event(), Event()

        def checking():
            loop.call_soon_threadsafe(started.set)
            release.wait(3)
            return False

        monkeypatch.setattr(whisper, "installed", checking)
        monkeypatch.setattr(whisper, "load_runtime", lambda: True)
        speech, sink = FakeSpeech(), io.BytesIO()
        with request_pipe() as (source, writer):
            writer.write(b"listen\n")
            task = asyncio.create_task(
                serve(source, sink, speech, tmp_path / "stop", select_engine=True)
            )
            try:
                await asyncio.wait_for(started.wait(), 2)
                writer.close()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 2)
            finally:
                release.set()
            assert not speech.calls and not sink.getvalue()

    asyncio.run(exercise())


@pytest.mark.parametrize("mode", ["direct", "wake"])
def test_spoken_request_is_text_only_and_reply_cannot_inject_events(mode):
    events = []
    calls = []

    async def speech(kind, ready, **options):
        calls.append(kind)
        ready()
        if kind == "speak":
            assert len(options["text"]) <= 320
            assert len(options["text"].encode()) <= 1024
            return {"done": True}
        return {"text": "Hey Jarvis" if kind == "wake" else "Open my files", "confidence": 0.9}

    async def model(prompt):
        assert prompt == "Open my files"
        calls.append("generate")
        return "No.\nquestion injected " + "😀" * 400

    asyncio.run(turn(mode, "", lambda *event: events.append(event), speech, model=model))
    assert calls == (["wake"] if mode == "wake" else []) + ["dictate", "generate", "speak"]
    assert events[-2][0] == "reply" and events[-2][1].isprintable()
    assert events[-1] == ("stage", "speaking")
    assert all(event != "question" for event, _ in events)


@pytest.mark.parametrize("error", [SpeechError, TimeoutError])
def test_unavailable_conversation_is_private_and_does_not_fall_back_to_review(error):
    async def dictate(ready, transcribing, **options):
        ready()
        transcribing()
        return {"text": "private", "confidence": 0.9}

    async def model(prompt):
        raise error("private failure")

    events = []
    speech = FakeSpeech()
    asyncio.run(
        turn("direct", "", lambda *event: events.append(event), speech, dictate, model=model)
    )
    assert not speech.calls
    assert events[-1][0] == "notice"
    assert "private" not in str(events)


def test_mute_cancels_generation_before_playback(tmp_path):
    async def exercise():
        started = asyncio.Event()

        async def dictate(ready, transcribing, **options):
            ready()
            transcribing()
            return {"text": "private", "confidence": 0.9}

        async def model(prompt):
            started.set()
            await asyncio.Event().wait()

        speech, sink = FakeSpeech(), io.BytesIO()
        with request_pipe() as (source, writer):
            writer.write(b"direct\n")
            task = asyncio.create_task(
                serve(source, sink, speech, tmp_path / "stop", dictate, model=model)
            )
            await asyncio.wait_for(started.wait(), 2)
            writer.close()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        assert not speech.calls
        assert sink.getvalue().splitlines() == [
            b"stage opening",
            b"stage listening",
            b"stage transcribing",
        ]

    asyncio.run(exercise())


class HandsFree:
    """Scripted standby reads and utterances. Raises once the script runs out."""

    def __init__(self, utterances, standby="Hey Jarvis", confidence=0.9):
        self.utterances = list(utterances)
        self.standby, self.confidence = standby, confidence
        self.calls = []

    async def __call__(self, mode, ready, *, text="", fixture=None, on_level=None):
        self.calls.append((mode, text, fixture))
        ready()
        if on_level is not None:
            on_level(40)
        if mode == "speak":
            return {"done": True}
        if mode == "standby":
            return {"text": self.standby, "confidence": self.confidence}
        if mode == "dictate" and self.utterances:
            return {"text": self.utterances.pop(0), "confidence": 0.9}
        raise AssertionError(f"unexpected {mode}")


def run_handsfree(speech, model):
    events = []
    asyncio.run(pipe.handsfree(lambda *e: events.append(e), speech, None, model))
    return events


def test_handsfree_rearms_after_each_answer_until_stop_listening():
    prompts = []

    async def model(prompt):
        prompts.append(prompt)
        return "There are 7 days in a week."

    speech = HandsFree(["How many days are in a week", "  ", "Stop listening."])
    events = run_handsfree(speech, model)
    assert prompts == ["How many days are in a week"]
    assert [(m, t) for m, t, _ in speech.calls] == [
        ("standby", ""),
        ("speak", "Yes?"),
        ("dictate", ""),
        ("speak", "There are 7 days in a week."),
        ("standby", ""),
        ("speak", "Yes?"),
        ("dictate", ""),
        ("speak", "Nothing clear was heard."),
        ("standby", ""),
        ("speak", "Yes?"),
        ("dictate", ""),
        ("speak", "Hands-free is off."),
    ]
    # Only device levels and stages leave this session. No answer or transcript.
    assert {event for event, _ in events} == {"stage", "level"}
    assert ("level", "40") in events
    assert "private" not in str(events) and "7 days" not in str(events)


def test_handsfree_cancel_rearms_silently_and_commands_stay_local():
    async def model(prompt):
        pytest.fail("fixed commands and cancel never reach the model")

    speech = HandsFree(["Cancel.", "What time is it?", "stop listening"])
    run_handsfree(speech, model)
    spoken = [t for m, t, _ in speech.calls if m == "speak"]
    assert spoken[:2] == ["Yes?", "Yes?"]
    assert spoken[-1] == "Hands-free is off."
    assert "Cancelled." not in spoken


@pytest.mark.parametrize("standby,confidence", [("Jarvis", 0.9), ("Hey Jarvis", 0.29), ("", 0)])
def test_handsfree_fails_closed_without_a_confident_wake_phrase(standby, confidence):
    async def model(prompt):
        pytest.fail("no wake, no prompt")

    speech = HandsFree([], standby, confidence)
    with pytest.raises(SpeechError):
        run_handsfree(speech, model)
    assert [m for m, *_ in speech.calls] == ["standby"]


def test_handsfree_uses_live_microphone_wake_threshold():
    async def model(prompt):
        pytest.fail("stop listening stays local")

    speech = HandsFree(["stop listening"], confidence=0.3256)
    events = run_handsfree(speech, model)
    assert ("stage", "listening") in events
    assert [t for m, t, _ in speech.calls if m == "speak"] == ["Yes?", "Hands-free is off."]


def test_handsfree_is_a_bare_request_and_capture_kinds_only():
    assert parse(b"handsfree\n") == ("handsfree", "")
    with pytest.raises(ValueError):
        parse(b"handsfree now\n")
    # A single turn never matches "stop listening" outside hands-free.
    events = []

    async def model(prompt):
        return "Okay."

    work = turn(
        "direct", "", lambda *e: events.append(e), HandsFree(["stop listening"]), model=model
    )
    asyncio.run(work)
    assert ("notice", "Hands-free is off.") not in events
    assert events[-2] == ("reply", "Okay.")


def test_closing_stdin_cancels_handsfree_standby_and_writes_stages_only(tmp_path):
    async def exercise():
        waiting = asyncio.Event()

        class Standby(FakeSpeech):
            async def __call__(self, mode, ready, *, text="", fixture=None, on_level=None):
                assert mode == "standby"
                ready()
                waiting.set()
                await asyncio.Event().wait()

        sink = io.BytesIO()
        with request_pipe() as (reader, writer):
            writer.write(b"handsfree\n")
            work = asyncio.create_task(serve(reader, sink, Standby(), tmp_path / "stop"))
            await asyncio.wait_for(waiting.wait(), 2)
            writer.close()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(work, 2)
        assert sink.getvalue() == b"stage opening\nstage wake\n"

    asyncio.run(exercise())


class FakeChild:
    """A speech child that prints scripted lines. Never a real process."""

    def __init__(self, lines, delay=0.0):
        self.returncode = None
        self.stdin = self
        self.lines, self.delay = [json.dumps(x).encode() + b"\n" for x in lines], delay
        self.request = b""
        self.stdout = self

    def write(self, data):
        self.request += data

    async def drain(self):
        pass

    def close(self):
        pass

    async def readline(self):
        await asyncio.sleep(self.delay)
        return self.lines.pop(0) if self.lines else b""

    async def wait(self):
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode

    def kill(self):
        self.returncode = 1


def test_standby_levels_interleave_with_bounded_wake_reads(monkeypatch):
    child = FakeChild(
        [
            {"ready": True},
            {"level": 7},
            {"waiting": True},
            {"level": 15},
            {"text": "Hey Jarvis", "confidence": 0.3256},
        ]
    )

    async def spawn(*args, **kwargs):
        return child

    monkeypatch.setattr(windows.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    events = []
    result = asyncio.run(
        windows.operate("standby", lambda: events.append("wake"), on_level=events.append)
    )
    assert events == ["wake", 7, "wake", 15]
    assert result["text"] == "Hey Jarvis"
    assert json.loads(child.request)["meter"] is True


@pytest.mark.parametrize("mode", ["standby", "wake"])
def test_only_standby_renews_its_deadline_while_waiting(monkeypatch, mode):
    lines = (
        [{"ready": True}] + [{"waiting": True}] * 4 + [{"text": "Hey Jarvis", "confidence": 0.9}]
    )
    child = FakeChild(lines, delay=0.01)

    async def spawn(*args, **kwargs):
        assert "JARVIS_API_TOKEN" not in kwargs["env"]
        return child

    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(windows.asyncio, "create_subprocess_exec", spawn)
    readies = []
    work = windows.operate(mode, lambda: readies.append(1))
    if mode == "standby":
        assert asyncio.run(work) == {"text": "Hey Jarvis", "confidence": 0.9}
        assert len(readies) == 5
        assert json.loads(child.request) == {"mode": "standby", "text": "", "input": "microphone"}
    else:
        # Other modes never read past a waiting line, so it cannot renew their deadline.
        assert asyncio.run(work) == {"waiting": True}
        assert len(readies) == 1


@pytest.mark.parametrize("kind", ["direct", "wake"])
def test_spoken_look_announces_shows_looking_and_answers_aloud(kind):
    events, asked = [], []

    async def look(question):
        asked.append(question)
        return "A text editor.\nquestion injected"

    async def model(prompt):
        pytest.fail("a look never uses the text-only model")

    speech = HandsFree(["Look at my screen and tell me what app this is"])
    speech.standby = "unused"
    original = speech.__call__

    async def with_wake(mode, ready, **options):
        if mode == "wake":
            speech.calls.append((mode, "", None))
            ready()
            return {"text": "Hey Jarvis", "confidence": 0.9}
        return await original(mode, ready, **options)

    work = turn(kind, "", lambda *e: events.append(e), with_wake, model=model, look=look)
    asyncio.run(work)
    assert asked == ["What app this is?"]
    spoken = [t for m, t, _ in speech.calls if m == "speak"]
    assert spoken == [pipe.eyes.NOTICE, "A text editor. question injected"]
    stages = [v for e, v in events if e == "stage"]
    assert stages.index("looking") > stages.index("speaking")
    assert stages[-1] == "speaking"
    assert ("reply", "A text editor. question injected") in events
    assert all(e != "question" for e, _ in events)


@pytest.mark.parametrize("error", [pipe.eyes.LookUnavailable, TimeoutError, SpeechError])
def test_failed_look_ends_with_one_safe_notice(error):
    async def look(question):
        raise error("private window title")

    events = []
    speech = HandsFree(["what's on my screen"])
    asyncio.run(turn("direct", "", lambda *e: events.append(e), speech, look=look))
    assert events[-1] == ("notice", pipe.LOOK_FAILED)
    assert "private" not in str(events)
    assert [t for m, t, _ in speech.calls if m == "speak"] == [pipe.eyes.NOTICE]


def test_legacy_dictation_never_looks():
    # Legacy listen returns the phrase for review; only Talk turns may look.
    events = run("listen", "", FakeSpeech(heard="look at my screen"))
    assert events[-1] == ("question", "look at my screen")


class Brain:
    def __init__(self):
        self.asked, self.warmed = [], 0

    async def warm(self):
        self.warmed += 1

    async def generate(self, prompt, *, system, history):
        self.asked.append((prompt, history))
        assert "Today is" in system
        return SimpleNamespace(text=f"Answer {len(self.asked)}.")


def test_handsfree_remembers_only_answered_questions_and_warms_the_local_model():
    pytest.importorskip("httpx")
    brain = Brain()
    chosen = Conversation(provider=brain)
    said = ["Who was Einstein", "What time is it?", "When was he born", "stop listening"]

    class Speech(HandsFree):
        async def __call__(self, mode, ready, **options):
            await asyncio.sleep(0)
            return await super().__call__(mode, ready, **options)

    events = run_handsfree(Speech(said), chosen)
    assert brain.asked == [
        ("Who was Einstein", ()),
        ("When was he born", (("Who was Einstein", "Answer 1."),)),
    ]
    assert brain.warmed == 4
    assert "Einstein" not in str(events)


def test_conversation_is_bounded_and_forgotten_after_a_pause():
    pytest.importorskip("httpx")
    now = [1000.0]
    brain = Brain()
    chosen = Conversation(provider=brain, clock=lambda: now[0])
    for n in range(5):
        asyncio.run(chosen(f"q{n}"))
    assert [q for q, _ in brain.asked[-1][1]] == ["q1", "q2", "q3"]
    now[0] += 301
    asyncio.run(chosen("later"))
    assert brain.asked[-1] == ("later", ())


def test_a_hosted_model_is_never_contacted_before_a_question_and_never_falls_back():
    inference = pytest.importorskip("apps.backend.inference", exc_type=ImportError)

    class Broken(Brain):
        async def generate(self, prompt, **options):
            raise inference.ModelUnavailable("private")

    brain = Broken()
    chosen = Conversation("openai/test", brain)
    speech = HandsFree(["Who was Einstein", "stop listening"])
    run_handsfree(speech, chosen)
    assert brain.warmed == 0
    said = [t for m, t, _ in speech.calls if m == "speak"]
    assert "chosen model" in said[1] and "Ollama" not in said[1]


def test_voice_requests_accept_only_a_known_route():
    pytest.importorskip("httpx")
    assert parse(b"handsfree openai/gpt-5-mini\n") == ("handsfree", "openai/gpt-5-mini")
    assert parse(b"direct openrouter/org/model:free\n")[1] == "openrouter/org/model:free"
    for line in [b"direct other/x\n", b"wake openai/../x\n", b"listen openai/x\n"]:
        with pytest.raises(ValueError):
            parse(line)


def test_long_answers_stop_after_a_whole_sentence():
    answer = "The **first** sentence is long enough to keep on its own. " * 8
    said = pipe.spoken(answer)
    assert len(said) <= 320 and said.endswith("own.") and "*" not in said
    # The limit falls exactly on a space.
    text = "a" * 150 + ". " + "b" * 168 + " more words"
    assert text[320] == " " and pipe.spoken(text) == "a" * 150 + "."


def test_what_can_you_do_is_answered_without_a_model():
    async def model(prompt):
        pytest.fail("a small model invents abilities")

    events = []
    speech = HandsFree(["What can you do for me?"])
    asyncio.run(turn("direct", "", lambda *e: events.append(e), speech, model=model))
    assert "look at my screen" in str(events)
