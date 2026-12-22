"""Local Whisper dictation. Offline: no microphone, model, network or Windows speech child."""

import asyncio
import hashlib
import sys
import threading
from types import SimpleNamespace

import pytest

from apps.backend.voice import whisper
from apps.backend.voice.pipe import turn
from apps.backend.voice.windows import SpeechError

QUIET, LOUD = 50.0, 3000.0


def chunks(*levels):
    return iter([(rms, f"{i:04}".encode()) for i, rms in enumerate(levels)])


def test_nobody_speaking_ends_the_read_empty_after_the_wait():
    assert whisper.endpoint(chunks(*[QUIET] * 200), threading.Event()) == b""


def test_one_utterance_keeps_preroll_and_ends_after_a_second_of_quiet():
    levels = [QUIET] * 20 + [LOUD] * 5 + [QUIET] * 30
    audio = whisper.endpoint(chunks(*levels), threading.Event())
    kept = [int(audio[i : i + 4]) for i in range(0, len(audio), 4)]
    assert kept[0] == 20 - whisper.PREROLL_CHUNKS
    assert kept[-1] == 24 + whisper.SILENCE_CHUNKS


def test_steady_room_noise_is_not_speech():
    assert whisper.endpoint(chunks(*[900.0] * 200), threading.Event()) == b""


def test_quiet_question_survives_softer_syllables_after_wake():
    levels = [15] * 4 + [190] * 4 + [70] * 8 + [220] * 5 + [15] * 12
    audio = whisper.endpoint(chunks(*levels), threading.Event(), 80, 6)
    assert b"0020" in audio and audio.endswith(b"0026")


def test_quiet_background_cannot_start_or_prolong_an_unconfirmed_burst():
    levels = [10] * 5 + [180] * 2 + [70] * 90
    assert whisper.endpoint(chunks(*levels), threading.Event()) == b""
    assert whisper.endpoint(chunks(10, 180, 180), threading.Event()) == b""


def test_long_speech_is_cut_at_the_limit():
    audio = whisper.endpoint(chunks(QUIET, *[LOUD] * 400), threading.Event())
    assert len(audio) // 4 == whisper.MAX_SECONDS * 10 + 1


def test_stop_cancels_the_read():
    stop = threading.Event()
    stop.set()
    with pytest.raises(asyncio.CancelledError):
        whisper.endpoint(chunks(LOUD), stop)


def segment(text, probability=0.9):
    return SimpleNamespace(text=text, probability=probability)


def test_transcript_joins_segments_and_drops_sound_labels():
    result = whisper.transcript(
        [segment(" How many [MUSIC] days"), segment("in a\x07 week? ", 0.6)]
    )
    assert result == {"text": "How many days in a week?", "confidence": 0.6}


@pytest.mark.parametrize(
    "segments",
    [[], [segment("[BLANK_AUDIO]")], [segment("(silence)")], [segment("Hi", float("nan"))]],
)
def test_silence_and_unscored_text_are_nothing(segments):
    assert whisper.transcript(segments) == {"text": "", "confidence": 0}


def test_encoder_window_fits_the_audio():
    assert whisper.context(whisper.RATE * 3) == 150 + whisper.CONTEXT_MARGIN
    assert whisper.context(whisper.RATE * 60) == 1500


def test_missing_model_is_not_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(whisper, "MODEL", tmp_path / "absent.bin")
    assert not whisper.installed()


def served(tmp_path, data=b"model bytes"):
    source = tmp_path / "source.bin"
    source.write_bytes(data)
    return source.as_uri(), hashlib.sha256(data).hexdigest(), len(data)


def test_fetch_keeps_only_a_verified_model(tmp_path):
    url, digest, size = served(tmp_path)
    target = tmp_path / "models" / "m.bin"
    whisper.fetch(target, url, digest, size)
    assert target.read_bytes() == b"model bytes"
    assert [p.name for p in target.parent.iterdir()] == ["m.bin"]


@pytest.mark.parametrize("change", ["digest", "size"])
def test_fetch_refuses_a_mismatched_download(tmp_path, change):
    url, digest, size = served(tmp_path)
    if change == "digest":
        digest = "0" * 64
    else:
        size -= 1
    target = tmp_path / "models" / "m.bin"
    with pytest.raises(SpeechError):
        whisper.fetch(target, url, digest, size)
    assert not any(target.parent.iterdir())


def test_fetch_retries_connection_failures(tmp_path, monkeypatch):
    calls = []

    def flaky(*args):
        calls.append(args)
        if len(calls) < 3:
            raise ConnectionResetError

    monkeypatch.setattr(whisper, "_download", flaky)
    monkeypatch.setattr(whisper.time, "sleep", lambda _: None)
    whisper.fetch(tmp_path / "m.bin", "file:///x", "0" * 64, 1)
    assert len(calls) == 3
    calls.clear()
    monkeypatch.setattr(whisper, "_download", lambda *a: (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        whisper.fetch(tmp_path / "m.bin", "file:///x", "0" * 64, 1)


class Wake:
    def __init__(self):
        self.calls = []

    async def __call__(self, mode, ready, *, text="", fixture=None):
        self.calls.append(mode)
        ready()
        if mode in {"speak", "render"}:
            return {"done": True}
        return {"text": "Hey Jarvis" if mode == "wake" else "windows text", "confidence": 0.9}


HEARD_WAKE = {"text": "Hey, Jarvis.", "confidence": 0.58}


def run(kind, text, result, wake=HEARD_WAKE):
    events, speech = [], Wake()

    async def dictate(listening, transcribing, **kw):
        listening()
        transcribing()
        return wake if kw.get("wake") else result

    async def model(question):
        speech.calls.append(("local", question))
        return "Local answer"

    asyncio.run(turn(kind, text, lambda *e: events.append(e), speech, dictate, model=model))
    return events, speech.calls


def test_live_question_comes_from_whisper_and_shows_the_mic_closed_while_transcribing():
    events, calls = run("listen", "", {"text": "How many days are in a week?", "confidence": 0.7})
    assert events == [
        ("stage", "opening"),
        ("stage", "wake"),
        ("stage", "transcribing"),
        ("stage", "opening"),
        ("stage", "listening"),
        ("stage", "transcribing"),
        ("question", "How many days are in a week?"),
    ]
    assert calls == []


def test_whisper_command_is_answered_locally():
    events, calls = run("listen", "", {"text": "What time is it?", "confidence": 0.7})
    assert events[-2][0] == "reply" and calls == ["speak"]


def test_unsure_whisper_result_is_nothing_clear():
    result = {"text": "our guests", "confidence": whisper.CONFIDENCE - 0.01}
    events, _ = run("listen", "", result)
    assert events[-1] == ("notice", "Nothing clear was heard.")


@pytest.mark.parametrize("wake_silent", [True, False])
def test_silence_explains_input_level_without_speaking(wake_silent):
    silence = {"text": "", "confidence": 0, "no_speech": True}
    events, calls = run("listen", "", silence, silence if wake_silent else HEARD_WAKE)
    assert events[-1][0] == "notice" and "No speech detected" in events[-1][1]
    assert not calls


def test_generated_audio_checks_keep_windows_dictation():
    events, calls = run("fixture", "what is the date", {"text": "unused", "confidence": 1})
    assert calls[:2] == ["wake", "dictate"]
    assert ("stage", "transcribing") not in events


@pytest.mark.parametrize(
    "wake",
    [
        {"text": "Jarvis", "confidence": 0.31},
        {"text": "Hey Jervis!", "confidence": 0.9},
        {"text": "OK, Jarvis.", "confidence": 0.9},
        {"text": "Hey Jarvis. Hey Jarvis. Jarvis.", "confidence": 0.58},
    ],
)
def test_whisper_wake_accepts_the_name_and_near_spellings(wake):
    events, _ = run("listen", "", {"text": "Hello", "confidence": 0.9}, wake)
    assert ("notice", "Wake phrase not recognized.") not in events
    assert events[-2][0] == "reply"


@pytest.mark.parametrize(
    "wake",
    [
        {"text": "Jarvis", "confidence": 0.29},
        {"text": "What is the weather?", "confidence": 0.9},
        {"text": "Hey", "confidence": 0.9},
        {"text": "", "confidence": 0},
    ],
)
def test_whisper_wake_refuses_anything_else(wake):
    events, _ = run("listen", "", {"text": "Hello", "confidence": 0.9}, wake)
    assert events[-1] == ("notice", "Wake phrase not recognized.")
    assert ("stage", "listening") not in events


def test_wake_read_is_shorter():
    loud = chunks(QUIET, *[LOUD] * 200)
    audio = whisper.endpoint(loud, threading.Event(), whisper.WAKE_SECONDS * 10, 6)
    assert len(audio) // 4 == whisper.WAKE_SECONDS * 10 + 1


def test_question_said_with_the_name_needs_no_second_read():
    wake = {"text": "Hey Jarvis, how many days are in a week?", "confidence": 0.7}
    events, _ = run("listen", "", {"text": "unused", "confidence": 1}, wake)
    assert events[-1] == ("question", "how many days are in a week?")
    assert ("stage", "listening") not in events


def test_command_said_with_the_name_is_answered():
    wake = {"text": "Jarvis, what time is it?", "confidence": 0.7}
    events, calls = run("listen", "", {"text": "unused", "confidence": 1}, wake)
    assert events[-2][0] == "reply" and calls == ["speak"]


def test_unsure_words_after_the_name_are_read_again():
    wake = {"text": "Hey Jarvis our guests", "confidence": whisper.CONFIDENCE - 0.05}
    events, _ = run("listen", "", {"text": "How far is the moon?", "confidence": 0.8}, wake)
    assert ("stage", "listening") in events
    assert events[-1] == ("question", "How far is the moon?")


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Hey, Jarvis.", (True, "")),
        ("Hey Jarvis. Hey Jarvis. Jarvis.", (True, "")),
        ("Jervis, open the door!", (True, "open the door!")),
        ("Hey, Davis.", (True, "")),
        ("Hey, Yaviz, what time is it?", (True, "what time is it?")),
        ("Hey Dennis", (False, "")),
        ("Hey guys", (False, "")),
        ("Davis, open the door", (False, "")),
        ("Paris is lovely", (False, "")),
        ("Hey there Jarvis", (False, "")),
        ("What is the weather?", (False, "")),
        ("Hey", (False, "")),
    ],
)
def test_split_wake(text, expected):
    assert whisper.split_wake(text) == expected


def test_reads_never_carry_a_prompt():
    assert whisper.options(16000) == {"audio_ctx": whisper.context(16000)}


def test_a_short_blip_before_speaking_is_dropped():
    levels = [QUIET] * 5 + [LOUD] * 2 + [QUIET] * 20 + [LOUD] * 5 + [QUIET] * 30
    audio = whisper.endpoint(chunks(*levels), threading.Event())
    kept = [int(audio[i : i + 4]) for i in range(0, len(audio), 4)]
    assert kept[0] == 27 - whisper.PREROLL_CHUNKS
    assert 5 not in kept


def test_only_blips_end_the_read_empty():
    levels = ([QUIET] * 10 + [LOUD]) * 20
    assert whisper.endpoint(chunks(*levels), threading.Event()) == b""


class SilentDevice:
    """A winmm stand-in whose buffers never complete, like a device that stopped."""

    def __getattr__(self, name):
        return lambda *args: 0


def test_a_stalled_microphone_ends_the_read(monkeypatch):
    monkeypatch.setattr(whisper.ctypes, "WinDLL", lambda name: SilentDevice())
    monkeypatch.setattr(whisper, "STALL_SECONDS", 0.05)
    with whisper.microphone(threading.Event()) as buffers, pytest.raises(SpeechError):
        next(buffers)


def test_import_and_status_are_offline_and_reject_same_size_damage(tmp_path, monkeypatch, capsys):
    source = tmp_path / "private source.bin"
    source.write_bytes(b"valid")
    target = tmp_path / "models" / "model.bin"
    monkeypatch.setattr(whisper, "MODEL", target)
    monkeypatch.setattr(whisper, "SIZE", 5)
    monkeypatch.setattr(whisper, "SHA256", hashlib.sha256(b"valid").hexdigest())
    monkeypatch.setitem(sys.modules, "pywhispercpp", SimpleNamespace(model=None))
    monkeypatch.setitem(sys.modules, "pywhispercpp.model", SimpleNamespace())
    monkeypatch.setattr(whisper.urllib.request, "urlopen", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr(sys, "argv", ["whisper", "import", str(source)])
    whisper.main()
    assert target.read_bytes() == b"valid"
    source.write_bytes(b"wrong")
    with pytest.raises(SystemExit, match="^Model setup failed: SpeechError$"):
        whisper.main()
    assert target.read_bytes() == b"valid"
    assert len(list(target.parent.iterdir())) == 1
    monkeypatch.setattr(sys, "argv", ["whisper", "status"])
    whisper.main()
    out = capsys.readouterr().out
    assert "Whisper ready" in out and str(tmp_path) not in out
    target.write_bytes(b"wrong")
    with pytest.raises(SystemExit, match="Windows speech selected"):
        whisper.main()


class Device:
    """Fault-injection fixture. Only synthetic PCM buffers, never an OS device."""

    def __init__(self, fail="", length=whisper.CHUNK * 2):
        self.fail = fail
        self.length = length
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if self.fail == name:
                return 1
            if name == "waveInAddBuffer":
                header = args[1]._obj
                header.dwFlags |= whisper._DONE
                header.dwBytesRecorded = self.length
            return 0

        return call


@pytest.mark.parametrize(
    "failure,prepared",
    [
        ("waveInOpen", 0),
        ("waveInPrepareHeader", 0),
        ("waveInAddBuffer", 1),
        ("waveInStart", 4),
        ("waveInReset", 4),
        ("waveInUnprepareHeader", 4),
        ("waveInClose", 4),
    ],
)
def test_device_failure_does_not_rearm_and_next_turn_can_open(monkeypatch, failure, prepared):
    failed, replacement = Device(failure), Device()
    devices = iter([failed, replacement])
    monkeypatch.setattr(whisper.ctypes, "WinDLL", lambda _: next(devices))
    expected = (
        whisper.CaptureInterrupted
        if failure in {"waveInReset", "waveInUnprepareHeader", "waveInClose"}
        else whisper.InputUnavailable
    )
    with pytest.raises(expected), whisper.microphone(threading.Event()) as buffers:
        next(buffers)
    assert failed.calls.count("waveInOpen") == 1
    assert failed.calls.count("waveInUnprepareHeader") == prepared
    assert failed.calls.count("waveInClose") == int(failure != "waveInOpen")
    assert not replacement.calls
    with whisper.microphone(threading.Event()) as buffers:
        assert next(buffers) == (0.0, bytes(whisper.CHUNK * 2))
    assert replacement.calls[-1] == "waveInClose"


@pytest.mark.parametrize("length", [0, 1, whisper.CHUNK, whisper.CHUNK * 2 + 2, 2**32 - 1])
def test_bad_capture_length_discards_audio_and_releases_device(monkeypatch, length):
    device = Device(length=length)
    monkeypatch.setattr(whisper.ctypes, "WinDLL", lambda _: device)
    with (
        pytest.raises(whisper.CaptureInterrupted),
        whisper.microphone(threading.Event()) as buffers,
    ):
        next(buffers)
    assert device.calls[-1] == "waveInClose"
    assert device.calls.count("waveInAddBuffer") == 4


def test_cancelled_capture_never_opens_or_requeues(monkeypatch):
    device = Device()
    monkeypatch.setattr(whisper.ctypes, "WinDLL", lambda _: device)
    stop = threading.Event()
    stop.set()
    with pytest.raises(asyncio.CancelledError), whisper.microphone(stop):
        pytest.fail("opened after cancellation")
    assert not device.calls
    stop.clear()
    with whisper.microphone(stop) as buffers:
        stop.set()
        assert list(buffers) == []
    assert device.calls.count("waveInAddBuffer") == 4
    assert device.calls[-1] == "waveInClose"


def test_cancel_during_transcription_aborts_after_microphone_closed(monkeypatch):
    from contextlib import contextmanager

    closed = threading.Event()
    aborted = threading.Event()

    @contextmanager
    def capture(stop):
        try:
            yield chunks(QUIET, *[LOUD] * 5, *[QUIET] * 15)
        finally:
            closed.set()

    async def exercise():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        def transcribe(samples, *, abort_callback, **options):
            assert closed.is_set()
            loop.call_soon_threadsafe(started.set)
            for _ in range(200):
                if abort_callback():
                    aborted.set()
                    return []
                aborted.wait(0.01)
            raise AssertionError("decode was not cancelled")

        monkeypatch.setattr(whisper, "microphone", capture)
        monkeypatch.setattr(whisper, "_load", lambda: SimpleNamespace(transcribe=transcribe))
        task = asyncio.create_task(whisper.dictate(lambda: None, lambda: None))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(aborted.wait, 1)

    pytest.importorskip("numpy")
    asyncio.run(exercise())


def test_direct_answers_one_question_aloud_without_wake_or_review():
    events, calls = run("direct", "", {"text": "Where is Paris?", "confidence": 0.7})
    assert events == [
        ("stage", "opening"),
        ("stage", "listening"),
        ("stage", "transcribing"),
        ("heard", "Where is Paris?"),
        ("reply", "Local answer"),
        ("stage", "speaking"),
    ]
    assert calls == [("local", "Where is Paris?"), "speak"]


def test_optional_wake_and_low_scores_are_preview_only():
    question = {"text": "What time is it?", "confidence": 0.2}
    for kind in ("direct", "wake"):
        events, calls = run(kind, "", question, question)
        assert events[-2] == ("heard", question["text"])
        assert events[-1][0] == "notice"
        assert not calls
        assert not any(event in {"reply", "question"} for event, _ in events)
    events, calls = run(
        "wake", "", question, {"text": "Hey Jarvis, what time is it?", "confidence": 0.9}
    )
    assert calls == ["speak"]
    assert events[-3][0] == "heard"
    assert events[-2][0] == "reply"


def test_direct_windows_meter_and_untrusted_preview():
    events = []

    async def speech(mode, ready, **options):
        assert mode == "dictate"
        ready()
        options["on_level"](31)
        return {"text": "bad\nquestion injected", "confidence": 0.3}

    asyncio.run(turn("direct", "", lambda *event: events.append(event), speech))
    assert events == [
        ("stage", "opening"),
        ("stage", "listening"),
        ("level", "31"),
        ("notice", "Nothing clear was heard."),
    ]


def test_floor_ignores_a_dropped_buffer_and_keeps_a_soft_leading_word():
    room = [180] * 10 + [0] + [180] * 10
    assert whisper.endpoint(chunks(*room), threading.Event()) == b""
    levels = room + [250] * 6 + [900] * 5 + [0] + [180] * 20
    audio = whisper.endpoint(chunks(*levels), threading.Event())
    assert b"0021" in audio and audio.endswith(b"0041")


@pytest.mark.parametrize(
    "question",
    [
        "Hey, Jarvis. What time is it?",
        "Jarvis, what's the time?",
        "What’s the current time?",
        "Can you tell me what time it is, please?",
        "What time is it right now?",
        "Tell me the time.",
        "What is the local time?",
    ],
)
def test_direct_local_clock_is_spoken_without_model_review(question):
    events, calls = run("direct", "", {"text": question, "confidence": 0.9})
    assert calls == ["speak"]
    assert events[-2][0] == "reply" and events[-2][1].startswith("The time is ")
    assert events[-1] == ("stage", "speaking")
    assert all(kind != "question" for kind, _ in events)


@pytest.mark.parametrize(
    "question",
    [
        "What time is it in Tokyo?",
        "What is time?",
        "What is time travel?",
        "What time is it and open my email",
        "Tell me the time in UTC.",
        "What time is my appointment?",
    ],
)
def test_qualified_time_questions_go_to_text_only_model(question):
    events, calls = run("direct", "", {"text": question, "confidence": 0.9})
    assert calls == [("local", question), "speak"]
    assert ("reply", "Local answer") in events
