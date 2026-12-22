"""Opt-in wake, one utterance and one spoken response. No action dispatch."""

import asyncio
import re
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import StrEnum

from .windows import SpeechError, operate

# Real microphones scored "Jarvis" near 0.36 where generated audio scored above 0.9.
# The phrase is a filter on a turn the operator already started, never an identity check.
WAKE_CONFIDENCE = 0.3


class Stage(StrEnum):
    MUTED = "Muted · microphone off"
    START = "Opening microphone for one turn…"
    WAKE = "Listening · say Jarvis or Hey Jarvis"
    NEXT = "Preparing the second microphone read…"
    COMMAND = "Listening · say a command"
    DICTATE = "Listening · ask one question"
    REVIEW = "Microphone off · review before sending to local Ollama"
    THINK = "Microphone off · waiting for local Ollama"
    PLAY = "Microphone off · preparing reply"
    SPEAK = "Microphone off · speaking"


def recognized(result: dict, threshold: float) -> str:
    value = result.get("text")
    confidence = result.get("confidence")
    if (
        type(value) is not str
        or type(confidence) not in (int, float)
        or not threshold <= confidence <= 1
        or len(value) > 256
        or any(unicodedata.category(c).startswith("C") for c in value)
    ):
        return ""
    return value.strip()


# Match the whole question. A place, time zone or second request needs review.
_CLOCK = re.compile(
    r"(?:(?:hey |hello |hi |okay |ok )?jarvis )?"
    r"(?:please )?(?:(?:(?:can|could|would) you )?(?:please )?tell me )?"
    r"(?:what time (?:is it|it is)|(?:what(?: is|'s|s) )?"
    r"(?:the (?:(?:current|local) )?|(?:current|local) )time|time)"
    r"(?: (?:now|right now|currently))?(?: please)?(?: jarvis)?"
)


def asks_local_time(question: str) -> bool:
    """Recognize a standalone request for this computer's clock."""
    words = question.casefold().replace("’", "'")
    words = " ".join(re.sub(r"[.,?!]+", " ", words).split())
    return _CLOCK.fullmatch(words) is not None


def reply(command: str, now: datetime) -> str:
    return {
        "hello": "Hello. How can I help?",
        "what time is it": now.strftime("The time is %I:%M %p."),
        "what is the date": now.strftime("Today is %A, %B %d, %Y."),
        "help": "You can ask for the time or date, or say hello.",
    }.get(command.casefold(), "")


async def ask(question: str) -> str:
    try:
        from ..inference import ModelUnavailable, Ollama
    except ImportError:
        raise SpeechError from None
    try:
        answer = await Ollama().generate(question)
    except (ModelUnavailable, ValueError):
        raise SpeechError from None
    return answer.text


class Session:
    def __init__(self, notify: Callable[[Stage], None], speech=operate, model=ask):
        self.stage = Stage.MUTED
        self._notify = notify
        self._speech = speech
        self._model = model
        self._task: asyncio.Task | None = None

    def _set(self, stage: Stage) -> None:
        if stage is not Stage.MUTED and self._task and self._task.cancelling():
            raise asyncio.CancelledError
        self.stage = stage
        self._notify(stage)

    def listen(self, review: Callable[[str], Awaitable[bool]] | None = None) -> asyncio.Task:
        if self._task and not self._task.done():
            raise RuntimeError("Turn in progress")
        self._task = asyncio.create_task(self._turn(review))
        return self._task

    def mute(self) -> None:
        if self._task and not self._task.done() and not self._task.cancelling():
            self._task.cancel()

    async def _turn(self, review) -> str:
        try:
            self._set(Stage.START)
            wake = await self._speech("wake", lambda: self._set(Stage.WAKE))
            if recognized(wake, WAKE_CONFIDENCE).casefold() not in {"jarvis", "hey jarvis"}:
                return "Wake phrase not recognized."
            self._set(Stage.NEXT)
            if review is None:
                result = await self._speech("command", lambda: self._set(Stage.COMMAND))
                command = recognized(result, 0.65)
                if command.casefold() == "cancel":
                    return "Cancelled."
                response = reply(command, datetime.now())
            else:
                result = await self._speech("dictate", lambda: self._set(Stage.DICTATE))
                question = recognized(result, 0.5)
                if not question:
                    return "Question unclear."
                self._set(Stage.REVIEW)
                async with asyncio.timeout(30):
                    if await review(question) is not True:
                        return "Cancelled."
                self._set(Stage.THINK)
                async with asyncio.timeout(60):
                    answer = await self._model(question)
                response = " ".join(
                    "".join(
                        c
                        for c in answer
                        if not unicodedata.category(c).startswith("C") or c.isspace()
                    ).split()
                )[:320]
            if not response:
                return "No clear response."
            self._set(Stage.PLAY)
            result = await self._speech("speak", lambda: self._set(Stage.SPEAK), text=response)
            if result.get("done") is not True:
                raise SpeechError
            return "Reply finished."
        finally:
            self._set(Stage.MUTED)
