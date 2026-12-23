"""Validate one provider credential through read-only metadata. Never generate a prompt."""

import asyncio
import json
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from . import emergency
from .cloud import ENDPOINTS, auth_headers, destination

# Keep model discovery on the same fixed origin as generation.
CATALOGS = {
    name: url.rsplit("/", 2 if url.endswith("/chat/completions") else 1)[0] + "/models"
    for name, url in ENDPOINTS.items()
    if name != "gemini"
}
CATALOGS["gemini"] = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
ROUTER_KEY = "https://openrouter.ai/api/v1/key"
KEY_PREFIX = re.compile(r"^(?:sk-|AIza|AQ\.|gsk_|xai-)")
NON_CHAT = re.compile(
    r"(?:embed|moderation|whisper|transcri|realtime|audio|tts|image|dall-e|sora|video|rerank|ocr|voxtral|imagen|veo-|deep-research|instruct-legacy)",
    re.IGNORECASE,
)


def _models(name: str, data: dict[str, Any], key: str) -> list[str]:
    rows = data["models" if name == "gemini" else "data"]
    if not isinstance(rows, list):
        raise TypeError
    found: dict[str, None] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("active") is False or row.get("disabled"):
            continue
        if name == "gemini":
            model = row.get("name", "").removeprefix("models/")
            if "generateContent" not in row.get("supportedGenerationMethods", []):
                continue
        else:
            model = row.get("id")
        if (
            not isinstance(model, str)
            or key in model
            or KEY_PREFIX.match(model)
            or NON_CHAT.search(model)
        ):
            continue
        if name == "openai" and not model.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:")):
            continue
        if name == "mistral" and row.get("capabilities", {}).get("completion_chat") is False:
            continue
        if name == "openrouter" and "text" not in row.get("architecture", {}).get(
            "output_modalities", ["text"]
        ):
            continue
        try:
            destination(f"{name}/{model}")
        except ValueError:
            continue
        found[model] = None
        if len(found) == 1000:
            break
    return list(found)


async def _get(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    emergency.require_clear()
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        body = bytearray()
        async for part in response.aiter_bytes(16384):
            body.extend(part)
            if len(body) > 4_000_000:
                raise ValueError
    data = json.loads(body)
    if not isinstance(data, dict) or "error" in data:
        raise ValueError
    return data


async def verify(name: str, key: str, *, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Return only a controlled state and validated model IDs across the worker pipe."""
    if name not in CATALOGS:
        raise ValueError
    if not key or any(
        key.startswith(prefix) and provider != name
        for prefix, provider in (
            ("sk-or-v1-", "openrouter"),
            ("sk-proj-", "openai"),
            ("sk-svcacct-", "openai"),
            ("sk-ant-api", "anthropic"),
            ("AIza", "gemini"),
            ("AQ.", "gemini"),
            ("xai-", "xai"),
            ("gsk_", "groq"),
        )
    ):
        return "invalid"
    try:
        async with (
            asyncio.timeout(15),
            httpx.AsyncClient(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=10,
                headers=auth_headers(name, key),
            ) as client,
        ):
            if name == "openrouter":
                info = (await _get(client, ROUTER_KEY))["data"]
                if not isinstance(info, dict) or not isinstance(info.get("label"), str):
                    raise ValueError
                if info.get("disabled") or info.get("is_disabled") or info.get("expired"):
                    return "invalid"
                expires = info.get("expires_at")
                if expires and datetime.fromisoformat(expires) <= datetime.now(UTC):
                    return "invalid"
                if info.get("limit_remaining") is not None and info["limit_remaining"] <= 0:
                    return "quota"
            data = await _get(client, CATALOGS[name])
            models = _models(name, data, key)
            return "valid\n" + "\n".join(models) if models else "unavailable"
    except httpx.HTTPStatusError as exc:
        return {
            401: "invalid",
            403: "denied",
            402: "quota",
            429: "limited",
            400: "invalid" if name == "gemini" else "error",
        }.get(exc.response.status_code, "error")
    except (httpx.HTTPError, TimeoutError):
        return "offline"
    except (TypeError, ValueError, KeyError, AttributeError):
        return "error"
