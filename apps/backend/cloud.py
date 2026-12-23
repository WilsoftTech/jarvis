"""One approved desktop text request. Destinations are fixed, credentials are provider-specific."""

import asyncio
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

import httpx

from . import emergency, eyes
from .inference import Answer, ModelUnavailable, validate_prompt

ENDPOINTS = {
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "openai": "https://api.openai.com/v1/responses",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent",
    "deepseek": "https://api.deepseek.com/chat/completions",
    "xai": "https://api.x.ai/v1/responses",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
ROUTER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9._-]+)?(?::[A-Za-z0-9_-]+)?")


def destination(route: str) -> tuple[str, str]:
    name, _, model = route.partition("/")
    pattern = ROUTER_ID if name in ("openrouter", "groq") else MODEL_ID
    if name not in ENDPOINTS or len(model) > 128 or ".." in model or not pattern.fullmatch(model):
        raise ValueError
    return name, model


def auth_headers(name: str, key: str) -> dict[str, str]:
    if name == "gemini":
        return {"x-goog-api-key": key}
    if name == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"}


def payload(name: str, model: str, prompt: str) -> dict[str, Any]:
    if name == "gemini":
        return {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": 2048},
        }
    if name in ("openai", "xai"):
        return {"model": model, "input": prompt, "store": False, "max_output_tokens": 2048}
    return {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 2048}


def extract(name: str, data: dict[str, Any]) -> Answer:
    if name == "gemini":
        item = data["candidates"][0]
        pieces = [p["text"] for p in item["content"]["parts"] if not p.get("thought")]
        reason = item["finishReason"]
    elif name == "anthropic":
        pieces = [p["text"] for p in data["content"] if p["type"] == "text"]
        reason = {"end_turn": "stop", "max_tokens": "length"}[data["stop_reason"]]
    elif name in ("openai", "xai"):
        pieces = [
            p["text"]
            for msg in data["output"]
            if msg["type"] == "message"
            for p in msg["content"]
            if p["type"] == "output_text"
        ]
        reason = data["status"]
    else:
        item = data["choices"][0]
        pieces = [item["message"]["content"]]
        reason = item["finish_reason"]
    text = "".join(pieces).strip()
    if (
        not text
        or len(text.encode()) > 60000
        or reason not in ("stop", "STOP", "completed", "length", "MAX_TOKENS", "incomplete")
    ):
        raise ModelUnavailable
    return Answer(text, reason in ("length", "MAX_TOKENS", "incomplete"), 0, 0)


@dataclass(frozen=True)
class Cloud:
    route: str
    transport: httpx.AsyncBaseTransport | None = None

    async def generate(self, prompt: str, *, reasoning: bool = False) -> Answer:
        from .model_keys import read_key

        validate_prompt(prompt)
        if reasoning or not prompt.isprintable() or eyes.asks_to_look(prompt) is not None:
            raise ModelUnavailable
        name, model = destination(self.route)
        emergency.require_clear()
        key = read_key(name)
        if not key:
            raise ModelUnavailable
        headers = auth_headers(name, key)
        try:
            async with (
                asyncio.timeout(80),
                httpx.AsyncClient(
                    trust_env=False, follow_redirects=False, transport=self.transport, timeout=75
                ) as client,
            ):
                emergency.require_clear()
                async with client.stream(
                    "POST",
                    ENDPOINTS[name].format(model),
                    headers=headers,
                    json=payload(name, model, prompt),
                ) as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for chunk in response.aiter_bytes(16384):
                        body.extend(chunk)
                        if len(body) > 512000:
                            raise ModelUnavailable
                    return extract(name, json.loads(body))
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ModelUnavailable from None


if __name__ == "__main__":
    from .desktop import answer

    try:
        source = sys.stdin.buffer.raw
        route = source.readline(160).decode("ascii").rstrip("\n")
        destination(route)
        result = asyncio.run(emergency.guarded(answer(Cloud(route), source, allow_capture=False)))
        sys.stdout.buffer.write(result.encode())
    except (
        ValueError,
        OSError,
        ModelUnavailable,
        emergency.EmergencyActive,
        asyncio.CancelledError,
    ):
        raise SystemExit(1) from None
