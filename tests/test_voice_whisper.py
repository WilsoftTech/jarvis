"""Local Whisper dictation. Offline: no microphone, model, network or Windows speech child."""

import asyncio
import hashlib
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


def run(kind, text, result):
    events, speech = [], Wake()

    async def dictate(listening, transcribing):
        listening()
        transcribing()
        return result

    asyncio.run(turn(kind, text, lambda *e: events.append(e), speech, dictate))
    return events, speech.calls


def test_live_question_comes_from_whisper_and_shows_the_mic_closed_while_transcribing():
    events, calls = run("listen", "", {"text": "How many days are in a week?", "confidence": 0.7})
    assert events[-3:] == [
        ("stage", "listening"),
        ("stage", "transcribing"),
        ("question", "How many days are in a week?"),
    ]
    assert calls == ["wake"]


def test_whisper_command_is_answered_locally():
    events, calls = run("listen", "", {"text": "What time is it?", "confidence": 0.7})
    assert events[-2][0] == "reply" and calls == ["wake", "speak"]


def test_unsure_whisper_result_is_nothing_clear():
    result = {"text": "our guests", "confidence": whisper.CONFIDENCE - 0.01}
    events, _ = run("listen", "", result)
    assert events[-1] == ("notice", "Nothing clear was heard.")


def test_generated_audio_checks_keep_windows_dictation():
    events, calls = run("fixture", "what is the date", {"text": "unused", "confidence": 1})
    assert calls[:2] == ["wake", "dictate"]
    assert ("stage", "transcribing") not in events
