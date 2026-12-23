"""Offline provider contracts. No live secrets, desktop profile or network."""

import asyncio
import io
import json

import httpx
import pytest

from apps.backend import cloud, desktop, emergency, model_keys
from apps.backend.inference import ModelUnavailable

KEY = "synthetic-provider-key"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(emergency, "DEFAULT_FLAG", tmp_path / "stop")
    monkeypatch.setattr(model_keys, "read_key", lambda name: KEY + name)


@pytest.mark.parametrize("name", cloud.ENDPOINTS)
def test_provider_contract(name):
    def reply(request):
        assert str(request.url) == cloud.ENDPOINTS[name].format("example")
        assert KEY not in str(request.url) and KEY.encode() not in request.content
        body = json.loads(request.content)
        if name == "gemini":
            assert request.headers["x-goog-api-key"] == KEY + name
            assert body["contents"] == [{"parts": [{"text": "example question"}]}]
            return httpx.Response(
                200,
                json={
                    "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}]
                },
            )
        if name == "anthropic":
            assert request.headers["x-api-key"] == KEY + name
            assert request.headers["anthropic-version"] == "2023-06-01"
            return httpx.Response(
                200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}
            )
        assert request.headers["authorization"] == "Bearer " + KEY + name
        assert body["model"] == "example"
        if name in ("openai", "xai"):
            assert body["input"] == "example question" and body["store"] is False
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": "ok"}]}
                    ],
                },
            )
        assert body["messages"] == [{"role": "user", "content": "example question"}]
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": "ok"}}]}
        )

    client = cloud.Cloud(name + "/example", httpx.MockTransport(reply))
    assert asyncio.run(client.generate("example question")).text == "ok"


@pytest.mark.parametrize(
    "route",
    [
        "unknown/a",
        "gemini/../../path",
        "openai/http://bad",
        "xai/",
        "openrouter/a?x",
        "deepseek/a\nb",
    ],
)
def test_reject_route(route):
    with pytest.raises(ValueError):
        cloud.destination(route)


@pytest.mark.parametrize("status", [301, 401, 429, 500, 200])
def test_no_fallback_or_error_content(status):
    calls = []

    def reject(request):
        calls.append(request.url.host)
        return httpx.Response(status, headers={"location": "https://example.invalid"}, text=KEY)

    client = cloud.Cloud("openrouter/openrouter/free", httpx.MockTransport(reject))
    with pytest.raises(ModelUnavailable) as exc:
        asyncio.run(client.generate("test"))
    assert calls == ["openrouter.ai"]
    assert KEY not in str(exc.value)


def test_no_image_no_missing_key_no_stop(monkeypatch):
    client = cloud.Cloud("openai/test", httpx.MockTransport(lambda _: pytest.fail("network")))
    with pytest.raises(ModelUnavailable):
        asyncio.run(desktop.answer(client, io.BytesIO(b"look at my screen\n"), allow_capture=False))
    monkeypatch.setattr(model_keys, "read_key", lambda _: None)
    with pytest.raises(ModelUnavailable):
        asyncio.run(client.generate("hello"))
    emergency.trigger()
    with pytest.raises(emergency.EmergencyActive):
        asyncio.run(client.generate("hello"))


def test_key_policy():
    assert model_keys.manage("gemini", "status", "") == "saved"
    with pytest.raises(ValueError):
        model_keys.manage("bad", "save", KEY)
    with pytest.raises(ValueError):
        model_keys.manage("openai", "save", "example\nsecond")
    assert model_keys._target("openai") != model_keys._target("openrouter")


@pytest.mark.parametrize("name", cloud.ENDPOINTS)
def test_spoken_questions_carry_instructions_and_recent_turns(name):
    body = cloud.payload(name, "m", "And then?", "Be brief", (("First?", "One."),))
    said = json.dumps(body)
    assert said.count("Be brief") == 1
    assert said.index("First?") < said.index("One.") < said.index("And then?")
    if name == "gemini":
        assert body["systemInstruction"] == {"parts": [{"text": "Be brief"}]}
        assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    elif name == "anthropic":
        assert body["system"] == "Be brief"
        assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    elif name in ("openai", "xai"):
        assert body["instructions"] == "Be brief" and body["store"] is False
    else:
        assert body["messages"][0] == {"role": "system", "content": "Be brief"}
