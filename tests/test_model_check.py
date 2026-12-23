"""Synthetic provider metadata only. No network, application credentials or persisted secrets."""

import asyncio

import httpx
import pytest

from apps.backend import emergency, model_check, model_keys

KEY = "synthetic-test-value"


@pytest.mark.parametrize("provider", model_check.CATALOGS)
def test_key_and_model_discovery(provider):
    requests = []

    def respond(request):
        url = str(request.url)
        requests.append(url)
        assert request.method == "GET" and KEY not in url and not request.content
        assert KEY in (
            request.headers.get("authorization")
            or request.headers.get("x-api-key")
            or request.headers.get("x-goog-api-key")
        )
        if url == model_check.ROUTER_KEY:
            return httpx.Response(200, json={"data": {"label": "fixture", "limit_remaining": None}})
        if provider == "gemini":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gpt-test",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {"name": "models/other", "supportedGenerationMethods": ["embedContent"]},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "gpt-test"},
                    {"id": "gpt-test"},
                    {"id": "gpt-embedding"},
                    {"id": "gpt-invalid\nvalue"},
                    {"id": "gpt-" + KEY},
                    {"id": "gpt-off", "active": False},
                ]
            },
        )

    result = asyncio.run(model_check.verify(provider, KEY, transport=httpx.MockTransport(respond)))
    assert result == "valid\ngpt-test"
    assert requests == ([model_check.ROUTER_KEY] if provider == "openrouter" else []) + [
        model_check.CATALOGS[provider]
    ]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "invalid"),
        (403, "denied"),
        (429, "limited"),
        (402, "quota"),
        (500, "error"),
        (302, "error"),
        (200, "error"),
    ],
)
def test_rejected_or_uncertain(status, expected):
    def respond(request):
        assert request.url.host == "api.openai.com"
        return httpx.Response(status, headers={"location": "https://example.invalid"}, text=KEY)

    assert (
        asyncio.run(model_check.verify("openai", KEY, transport=httpx.MockTransport(respond)))
        == expected
    )


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"is_disabled": True}, "invalid"),
        ({"limit_remaining": 0}, "quota"),
        ({"expired": True}, "invalid"),
        ({"expires_at": "2000-01-01T00:00:00Z"}, "invalid"),
    ],
)
def test_router_rejects_before_catalog(details, expected):
    def respond(request):
        assert str(request.url) == model_check.ROUTER_KEY
        return httpx.Response(200, json={"data": {"label": "fixture", **details}})

    assert (
        asyncio.run(model_check.verify("openrouter", KEY, transport=httpx.MockTransport(respond)))
        == expected
    )


def test_mismatched_provider_never_receives_key():
    transport = httpx.MockTransport(lambda _: pytest.fail("unexpected request"))
    result = asyncio.run(
        model_check.verify("deepseek", "sk-or-v1-synthetic-test-data", transport=transport)
    )
    assert result == "invalid"


def test_network_failure_and_stop():
    def timeout(request):
        raise httpx.ReadTimeout(KEY)

    assert (
        asyncio.run(model_check.verify("groq", KEY, transport=httpx.MockTransport(timeout)))
        == "offline"
    )
    emergency.trigger()
    with pytest.raises(emergency.EmergencyActive):
        asyncio.run(model_check.verify("groq", KEY, transport=httpx.MockTransport(timeout)))


def test_save_rechecks_and_preserves_old_key(monkeypatch):
    monkeypatch.setattr(model_keys, "_api", lambda: pytest.fail("unexpected credential write"))
    monkeypatch.setattr(model_keys, "read_key", lambda provider: KEY)

    async def verify(provider, key):
        assert provider == "openai" and key == KEY
        return "invalid"

    monkeypatch.setattr(model_check, "verify", verify)
    assert model_keys.manage("openai", "check", KEY) == "invalid"
    assert model_keys.manage("openai", "save", KEY, "gpt-test") == "invalid"
    assert model_keys.manage("openai", "use", "", "gpt-test") == "invalid"

    async def valid(provider, key):
        return "valid\ngpt-test"

    monkeypatch.setattr(model_check, "verify", valid)
    assert model_keys.manage("openai", "save", KEY, "other") == "unavailable"
    assert model_keys.manage("openai", "use", "", "gpt-test") == "saved"
