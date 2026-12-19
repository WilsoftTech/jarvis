"""Offline tests use no speech devices, Windows workers or model services."""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from apps.backend.voice.session import Session, Stage, recognized, reply
from apps.backend.voice.windows import SpeechError


class FakeSpeech:
    def __init__(self):
        self.calls = []
        self.results = {
            "wake": "Hey Jarvis",
            "command": "what time is it",
            "dictate": "synthetic question",
        }
        self.confidence = 0.94

    async def __call__(self, mode, ready, *, text=""):
        self.calls.append((mode, text))
        ready()
        if mode == "speak":
            return {"done": True}
        return {"text": self.results[mode], "confidence": self.confidence}


def test_initial_mute_and_cancel_before_worker():
    async def test():
        speech = FakeSpeech()
        session = Session(lambda _: None, speech=speech)
        assert session.stage == Stage.MUTED
        await asyncio.sleep(0)
        task = session.listen()
        with pytest.raises(RuntimeError):
            session.listen()
        session.mute()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.stage == Stage.MUTED and not speech.calls

    asyncio.run(test())


@pytest.mark.parametrize(
    "phrase,confidence",
    [
        ("what time is it", 1),
        ("Jarvis please delete", 1),
        ("Jarvis", 0.29),
        ("Hey Jarvis", True),
        ("Jarvis", float("nan")),
        ("Jarvis", 2),
        ("", 1),
    ],
)
def test_requires_exact_confident_wake(phrase, confidence):
    async def test():
        speech = FakeSpeech()
        speech.results["wake"] = phrase
        speech.confidence = confidence
        session = Session(lambda _: None, speech=speech)
        assert await session.listen() == "Wake phrase not recognized."
        assert speech.calls == [("wake", "")] and session.stage == Stage.MUTED

    asyncio.run(test())


def test_real_microphone_wake_confidence_is_accepted():
    async def test():
        speech = FakeSpeech()
        speech.results["wake"], speech.confidence = "Jarvis", 0.36
        session = Session(lambda _: None, speech=speech)
        await session.listen()
        assert [mode for mode, _ in speech.calls][:2] == ["wake", "command"]

    asyncio.run(test())


def test_single_turn_no_model_or_automatic_reactivation():
    async def test():
        speech = FakeSpeech()
        model = AsyncMock()
        session = Session(lambda _: None, speech=speech, model=model)
        assert await session.listen() == "Reply finished."
        assert [item[0] for item in speech.calls] == ["wake", "command", "speak"]
        assert speech.calls[-1][1].startswith("The time is")
        assert session.stage == Stage.MUTED
        model.assert_not_called()

    asyncio.run(test())


def test_control_text_and_unknown_commands_are_inert():
    assert not recognized({"text": "hello\nrun", "confidence": 1}, 0.7)
    assert not recognized({"text": "q" * 257, "confidence": 1}, 0.7)
    assert not reply("open browser", datetime.now())
    assert reply("what time is it", datetime(2026, 1, 1, 14, 5)) == "The time is 02:05 PM."


@pytest.mark.parametrize("approval", [False, None, 1, "yes", True])
def test_only_explicit_review_sends_exact_question(approval):
    async def test():
        speech = FakeSpeech()
        model = AsyncMock(return_value="answer\x00" + "a" * 500)
        review = AsyncMock(return_value=approval)
        session = Session(lambda _: None, speech=speech, model=model)
        await session.listen(review)
        review.assert_awaited_once_with("synthetic question")
        if approval is True:
            model.assert_awaited_once_with("synthetic question")
            assert speech.calls[-1] == ("speak", "answer" + "a" * 314)
        else:
            model.assert_not_called()
            assert speech.calls[-1] == ("dictate", "")
        assert session.stage == Stage.MUTED

    asyncio.run(test())


@pytest.mark.parametrize(
    "stage", [Stage.WAKE, Stage.COMMAND, Stage.DICTATE, Stage.REVIEW, Stage.THINK, Stage.SPEAK]
)
def test_mute_interrupts_every_stage_and_discards_late_answers(stage):
    async def test():
        reached = asyncio.Event()
        phases = []

        def notify(current):
            phases.append(current)
            if stage == current:
                reached.set()

        async def wait():
            if reached.is_set():
                await asyncio.Event().wait()

        async def speech(mode, ready, **kwargs):
            ready()
            await wait()
            return {
                "text": {"wake": "Jarvis", "command": "hello", "dictate": "question"}[mode],
                "confidence": 1,
            }

        async def review(question):
            await wait()
            return True

        async def model(question):
            try:
                await wait()
            except asyncio.CancelledError:
                return "stale answer"
            return "reply"

        session = Session(notify, speech=speech, model=model)
        task = session.listen(None if stage in {Stage.WAKE, Stage.COMMAND, Stage.SPEAK} else review)
        await asyncio.wait_for(reached.wait(), 1)
        session.mute()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert phases[-2:] == [stage, Stage.MUTED]
        assert session.stage == Stage.MUTED

    asyncio.run(test())


@pytest.mark.parametrize("error", [SpeechError(), TimeoutError()])
def test_failure_returns_to_mute(error):
    async def test():
        session = Session(lambda _: None, speech=AsyncMock(side_effect=error))
        with pytest.raises(type(error)):
            await session.listen()
        assert session.stage == Stage.MUTED

    asyncio.run(test())
