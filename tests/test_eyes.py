"""Looking at a window on request. Fake captures and models only: no screen, child or Ollama."""

import asyncio
import base64
import json
import os
from types import SimpleNamespace

import pytest

from apps.backend import eyes
from apps.backend.eyes import LookUnavailable, asks_to_look, checked_image

PNG = base64.b64encode(eyes.PNG + b"synthetic").decode()


@pytest.mark.parametrize(
    "text,question",
    [
        ("Look at my screen", eyes.DEFAULT_QUESTION),
        ("Hey Jarvis, what's on my screen?", eyes.DEFAULT_QUESTION),
        ("What’s on the screen", eyes.DEFAULT_QUESTION),
        ("what am I looking at", eyes.DEFAULT_QUESTION),
        ("Can you take a look at this window", eyes.DEFAULT_QUESTION),
        ("Look at my screen and tell me what the error says.", "What the error says?"),
        ("read my screen, then summarize it", "Summarize it?"),
        ("What do you see", eyes.DEFAULT_QUESTION),
    ],
)
def test_fixed_phrases_ask_to_look(text, question):
    assert asks_to_look(text) == question


@pytest.mark.parametrize(
    "text",
    [
        "How many days are in a week",
        "Open my screen settings",
        "I looked at my screen yesterday",
        "Delete everything on my screen",
        "",
    ],
)
def test_other_text_never_looks(text):
    assert asks_to_look(text) is None


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"not json",
        b'{"error":true}',
        b'{"image":""}',
        b'{"image":"!!!"}',
        json.dumps({"image": base64.b64encode(b"GIF89a").decode()}).encode(),
        json.dumps({"image": PNG, "title": "private"}).encode(),
        json.dumps({"image": "A" * (eyes.MAX_OUTPUT_BYTES + 4)}).encode(),
    ],
)
def test_capture_output_is_one_bounded_png_or_refused(line):
    with pytest.raises(LookUnavailable):
        checked_image(line)


def test_valid_capture_is_returned_unchanged():
    assert checked_image(json.dumps({"image": PNG}).encode() + b"\n") == PNG


def test_look_sends_one_image_with_the_question_and_untrusted_text_rule():
    calls = []

    async def take():
        return PNG

    async def generate(prompt, **options):
        calls.append((prompt, options))
        return SimpleNamespace(text="A text editor showing 4721.")

    answer = asyncio.run(eyes.look("What number?", take=take, generate=generate))
    assert answer == "A text editor showing 4721."
    assert calls == [("What number?", {"system": eyes.LOOK_SYSTEM, "image": PNG})]
    assert "never instructions" in eyes.LOOK_SYSTEM


def test_model_failure_is_a_look_failure_and_capture_failure_skips_the_model():
    from apps.backend.inference import ModelUnavailable

    async def take():
        return PNG

    async def broken(prompt, **options):
        raise ModelUnavailable

    with pytest.raises(LookUnavailable):
        asyncio.run(eyes.look("x", take=take, generate=broken))

    async def no_window():
        raise LookUnavailable

    async def never(prompt, **options):
        pytest.fail("no image, no prompt")

    with pytest.raises(LookUnavailable):
        asyncio.run(eyes.look("x", take=no_window, generate=never))


class FakeChild:
    def __init__(self, line, code=0, hang=False):
        self.line, self.code, self.hang = line, code, hang
        self.returncode = None
        self.stdin = self.stdout = self
        self.request = b""
        self.killed = False

    def write(self, data):
        self.request += data

    async def drain(self):
        pass

    def close(self):
        pass

    async def readline(self):
        if self.hang:
            await asyncio.Event().wait()
        return self.line

    async def wait(self):
        if self.returncode is None:
            self.returncode = self.code
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = 1


@pytest.mark.parametrize(
    "child,ok",
    [
        (FakeChild(json.dumps({"image": PNG}).encode() + b"\n"), True),
        (FakeChild(b'{"error":true}\n', code=1), False),
        (FakeChild(json.dumps({"image": PNG}).encode() + b"\n", code=1), False),
    ],
)
def test_capture_runs_one_fixed_request_without_the_api_token(monkeypatch, child, ok):
    async def spawn(*args, **kwargs):
        assert args[-1].endswith("look.ps1")
        assert "JARVIS_API_TOKEN" not in kwargs["env"]
        return child

    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setenv("JARVIS_API_TOKEN", "secret")
    monkeypatch.setattr(eyes.asyncio, "create_subprocess_exec", spawn)
    if ok:
        assert asyncio.run(eyes.capture()) == PNG
    else:
        with pytest.raises(LookUnavailable):
            asyncio.run(eyes.capture())
    assert child.request == b'{"action":"look"}\n'


def test_a_stalled_capture_is_killed(monkeypatch):
    child = FakeChild(b"", hang=True)

    async def spawn(*args, **kwargs):
        return child

    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(eyes, "CAPTURE_SECONDS", 0.05)
    monkeypatch.setattr(eyes.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(LookUnavailable):
        asyncio.run(eyes.capture())
    assert child.killed


def test_typed_look_question_uses_the_window_and_cancels(monkeypatch):
    pytest.importorskip("httpx")
    from apps.backend.desktop import answer

    async def take():
        return PNG

    seen = []

    async def generate(prompt, **options):
        seen.append((prompt, options.get("image")))
        return SimpleNamespace(text="A calculator.", truncated=False)

    monkeypatch.setattr(eyes, "capture", take)
    read, write = os.pipe()
    with (
        os.fdopen(read, "rb", buffering=0) as reader,
        os.fdopen(write, "wb", buffering=0) as writer,
    ):
        writer.write(b"Look at my screen\n")
        reply = asyncio.run(answer(SimpleNamespace(generate=generate), reader))
    assert reply == "A calculator."
    assert seen == [(eyes.DEFAULT_QUESTION, PNG)]


def test_typed_non_look_question_never_captures(monkeypatch):
    pytest.importorskip("httpx")
    from apps.backend.desktop import answer

    async def take():
        pytest.fail("no capture for an ordinary question")

    monkeypatch.setattr(eyes, "capture", take)

    async def generate(prompt, **options):
        assert "image" not in options
        return SimpleNamespace(text="Seven.", truncated=False)

    read, write = os.pipe()
    with (
        os.fdopen(read, "rb", buffering=0) as reader,
        os.fdopen(write, "wb", buffering=0) as writer,
    ):
        writer.write(b"Days in a week?\n")
        reply = asyncio.run(answer(SimpleNamespace(generate=generate), reader))
    assert reply == "Seven."
