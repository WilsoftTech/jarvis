"""Spoken app tasks. Synthetic registry and fake speech only: nothing is planned or run."""

import asyncio

import pytest

from apps.backend.hands.registry import App
from apps.backend.hands.spoken import task_request
from apps.backend.voice import pipe


def app(name, title):
    return App(name, title, "C:/fixture.exe", "", "", "fixture.exe", ("launch", "type"))


APPS = {"notepad": app("notepad", "Notepad"), "calc": app("calc", "Calculator")}


@pytest.mark.parametrize(
    "text,request_text",
    [
        ("Open Notepad and type hello", "Open Notepad and type hello"),
        ("Hey Jarvis, open notepad.", "open notepad"),
        ("please launch the calculator", "launch the calculator"),
        ("In Notepad, type my shopping list", "In Notepad, type my shopping list"),
        ("Can you type 12 times 4 in Calculator?", "type 12 times 4 in Calculator"),
    ],
)
def test_action_phrases_naming_a_registered_app_become_tasks(text, request_text):
    assert task_request(text, APPS) == request_text


@pytest.mark.parametrize(
    "text",
    [
        "Write me a poem",
        "Open the pod bay doors",
        "What is Notepad?",
        "How do I open Notepad",
        "Open Notepadplus",
        "open " + "notepad " * 120,
    ],
)
def test_questions_and_unregistered_apps_stay_answers(text):
    assert task_request(text, APPS) is None


def test_no_registry_means_no_spoken_tasks():
    assert task_request("Open Notepad", {}) is None


class Fake:
    def __init__(self, heard):
        self.heard, self.calls = heard, []

    async def __call__(self, mode, ready, *, text="", fixture=None, on_level=None):
        self.calls.append((mode, text))
        ready()
        if mode == "speak":
            return {"done": True}
        if mode == "standby":
            return {"text": "Hey Jarvis", "confidence": 0.9}
        if self.heard:
            return {"text": self.heard.pop(0), "confidence": 0.9}
        raise AssertionError("script ended")


async def never(prompt):
    pytest.fail("a spoken task never reaches the text model")


def test_spoken_task_is_handed_to_the_host_and_confirmed_aloud():
    events = []
    speech = Fake(["Open Notepad and type hello"])
    work = pipe.turn(
        "direct", "", lambda *e: events.append(e), speech, model=never, apps=lambda: APPS
    )
    asyncio.run(work)
    assert ("task", "Open Notepad and type hello") in events
    assert speech.calls[-1] == ("speak", pipe.TASK_NOTICE)
    assert all(e not in {"question", "reply"} for e, _ in events)


def test_legacy_dictation_never_starts_tasks():
    events = []
    speech = Fake(["Open Notepad"])

    async def wake(mode, ready, **options):
        if mode == "wake":
            ready()
            return {"text": "Hey Jarvis", "confidence": 0.9}
        return await speech(mode, ready, **options)

    asyncio.run(pipe.turn("listen", "", lambda *e: events.append(e), wake, apps=lambda: APPS))
    assert events[-1] == ("question", "Open Notepad")
    assert all(e != "task" for e, _ in events)


def test_handsfree_forwards_tasks_but_not_transcripts(monkeypatch):
    monkeypatch.setattr(pipe, "registered_apps", lambda: APPS)
    events = []
    speech = Fake(["Open Calculator", "stop listening"])
    asyncio.run(pipe.handsfree(lambda *e: events.append(e), speech, None, never))
    assert ("task", "Open Calculator") in events
    assert {e for e, _ in events} == {"stage", "task"}
    assert ("speak", pipe.TASK_NOTICE) in speech.calls


def test_an_unreadable_registry_disables_spoken_tasks(monkeypatch):
    def broken(*args):
        raise pipe.AppsUnavailable

    monkeypatch.setattr(pipe, "load_registry", broken)
    assert pipe.registered_apps() == {}
