"""Bounded single-turn text generation. No tools, downloads or remote fallback."""

import asyncio
import json
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

import httpx

MODEL = "qwen3:1.7b"
MODEL_DIGEST = "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7"
MAX_PROMPT_BYTES = 1024
MAX_OUTPUT_TOKENS = 256
REASONING_TOKENS = 768
DEADLINE_SECONDS = 90


class ModelUnavailable(Exception):
    """The selected local model could not provide a complete response."""


@dataclass(frozen=True)
class Answer:
    text: str
    truncated: bool
    first_token_seconds: float
    tokens: int


class Provider(Protocol):
    async def generate(self, prompt: str, *, reasoning: bool = False) -> Answer: ...


SYSTEM = (
    "You are JARVIS, a local assistant. Answer clearly and concisely. "
    "The user may type or speak. Spoken questions are transcribed on this PC before you "
    "receive them, so answer what was said and do not claim you cannot hear the user. "
    "You cannot access files, the internet, use tools or perform actions. You have no live "
    "information such as weather, news, prices or the current time: say so plainly instead of "
    "guessing."
)


def validate_prompt(prompt: str) -> None:
    if not prompt.strip() or len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise ValueError("Expected 1–1024 UTF-8 bytes of nonblank text")


class Ollama:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport

    async def generate(
        self,
        prompt: str,
        *,
        reasoning: bool = False,
        system: str = SYSTEM,
        schema: dict | None = None,
        max_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> Answer:
        """schema constrains the reply to JSON. A caller's system text replaces the default."""
        validate_prompt(prompt)
        if not 0 < max_tokens <= 1024 or len(system.encode("utf-8")) > 4096:
            raise ValueError("Unsupported generation limits")
        started = perf_counter()
        try:
            async with (
                asyncio.timeout(DEADLINE_SECONDS),
                httpx.AsyncClient(
                    base_url="http://127.0.0.1:11434",
                    trust_env=False,
                    follow_redirects=False,
                    transport=self.transport,
                    timeout=httpx.Timeout(DEADLINE_SECONDS, connect=3),
                ) as client,
            ):
                # Check the known local artifact before transmitting the prompt.
                tags = await client.get("/api/tags")
                tags.raise_for_status()
                if not any(
                    item.get("name") == MODEL and item.get("digest") == MODEL_DIGEST
                    for item in tags.json()["models"]
                ):
                    raise ModelUnavailable
                payload = {
                    "model": MODEL,
                    "prompt": prompt,
                    "stream": True,
                    "think": reasoning,
                    "system": system,
                    "options": {
                        "num_ctx": 2048,
                        "temperature": 0,
                        "num_predict": REASONING_TOKENS if reasoning else max_tokens,
                    },
                }
                if schema is not None:
                    payload["format"] = schema
                async with client.stream("POST", "/api/generate", json=payload) as response:
                    response.raise_for_status()
                    parts = []
                    size = 0
                    first = 0.0
                    async for line in response.aiter_lines():
                        size += len(line)
                        if size > 512_000:
                            raise ModelUnavailable
                        event = json.loads(line)
                        if "error" in event or event.get("model") != MODEL:
                            raise ModelUnavailable
                        piece = event.get("response", "")
                        if not isinstance(piece, str):
                            raise ModelUnavailable
                        if piece:
                            if not parts:
                                first = perf_counter() - started
                            parts.append(piece)
                        if event.get("done") is True:
                            text = "".join(parts).strip()
                            reason = event.get("done_reason")
                            count = event.get("eval_count", 0)
                            if (
                                not text
                                or reason not in ("stop", "length")
                                or type(count) is not int
                            ):
                                raise ModelUnavailable
                            return Answer(text, reason == "length", first, count)
                    raise ModelUnavailable
        except httpx.TimeoutException:
            raise TimeoutError from None
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise ModelUnavailable from None
