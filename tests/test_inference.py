import asyncio
import json
import secrets
from datetime import datetime

import pytest

pytest.importorskip("fastapi", reason="Optional backend extra is absent")
import httpx

from apps.backend.core.config import ConfigurationError, Settings
from apps.backend.inference import MODEL, MODEL_DIGEST, Answer, ModelUnavailable, Ollama, dated
from apps.backend.main import create_app

TOKEN = secrets.token_hex(32)
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_private_route_is_opt_in():
    settings = Settings(_env_file=None)
    with pytest.raises(ConfigurationError):
        create_app(settings, token="short")

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(settings)), base_url="http://localhost"
        ) as client:
            assert (await client.post("/api/v1/ask", headers=AUTH)).status_code == 404

    asyncio.run(run())


def test_authentication_validation_and_errors():
    class Stub:
        calls = 0

        async def generate(self, prompt, *, reasoning=False):
            self.calls += 1
            if prompt == "missing":
                raise ModelUnavailable("PRIVATE_MARKER")
            if prompt == "timeout":
                raise TimeoutError("PRIVATE_MARKER")
            return Answer("fixture", False, 0, 1)

    stub = Stub()
    app = create_app(Settings(_env_file=None), token=TOKEN, provider=stub)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            path = "/api/v1/ask"
            for headers in ({}, {"Authorization": "Bearer wrong"}):
                assert (
                    await client.post(path, headers=headers, content="invalid")
                ).status_code == 401
            assert (await client.post(path, headers=AUTH, content="text")).status_code == 415
            for payload, status in [
                ({"prompt": ""}, 422),
                ({"prompt": "é" * 513}, 422),
                ({"prompt": 5}, 422),
                ({"prompt": "x", "model": "other"}, 422),
                ({"prompt": "x", "reasoning": "true"}, 422),
                ({"prompt": "PRIVATE_MARKER" * 900}, 413),
                ({"prompt": "missing"}, 503),
                ({"prompt": "timeout"}, 504),
            ]:
                response = await client.post(path, headers=AUTH, json=payload)
                assert response.status_code == status
                assert "PRIVATE_MARKER" not in response.text
            assert stub.calls == 2
            response = await client.post(path, headers=AUTH, json={"prompt": "hello"})
            assert response.json() == {"answer": "fixture", "truncated": False}
            assert response.headers["cache-control"] == "no-store"

    asyncio.run(run())


def test_cancel_and_busy():
    async def run():
        started, stopped = asyncio.Event(), asyncio.Event()

        class Stall:
            async def generate(self, prompt, *, reasoning=False):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        app = create_app(Settings(_env_file=None), token=TOKEN, provider=Stall())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost", headers=AUTH
        ) as client:
            data = {"prompt": "synthetic"}
            task = asyncio.create_task(client.post("/api/v1/ask", json=data))
            await asyncio.wait_for(started.wait(), 2)
            assert (await client.post("/api/v1/ask", json=data)).status_code == 429
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert stopped.is_set()

    asyncio.run(run())


@pytest.mark.parametrize(
    "mode", ["missing", "remote", "redirect", "partial", "error", "ok", "think"]
)
def test_local_protocol(mode):
    calls = []

    def handle(request):
        assert request.url.host == "127.0.0.1" and request.url.port == 11434
        calls.append(request.url.path)
        if request.url.path == "/api/tags":
            if mode == "redirect":
                return httpx.Response(302, headers={"location": "https://invalid.example"})
            model = {"name": MODEL, "digest": "unapproved" if mode == "remote" else MODEL_DIGEST}
            return httpx.Response(200, json={"models": [] if mode == "missing" else [model]})
        body = json.loads(request.content)
        # The instruct model rejects Ollama's thinking flag, so it is never sent.
        assert body["model"] == MODEL and "think" not in body
        assert "without Markdown" in body["system"]
        assert body["options"]["num_predict"] == (768 if mode == "think" else 256)
        lines = [
            {"model": MODEL, "thinking": "PRIVATE_MARKER", "done": False},
            {"model": MODEL, "response": "fixture", "done": False},
        ]
        if mode in ("ok", "think"):
            lines.append({"model": MODEL, "done": True, "done_reason": "stop", "eval_count": 1})
        elif mode == "error":
            lines.append({"error": "PRIVATE_MARKER"})
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

    model = Ollama(transport=httpx.MockTransport(handle))
    if mode in ("ok", "think"):
        assert asyncio.run(model.generate("test", reasoning=mode == "think")).text == "fixture"
    else:
        with pytest.raises(ModelUnavailable):
            asyncio.run(model.generate("test"))
    if mode in {"missing", "remote", "redirect"}:
        assert calls == ["/api/tags"]


def test_one_image_gets_a_larger_context_and_is_never_combined_with_reasoning():
    bodies = []

    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": MODEL_DIGEST}]})
        bodies.append(json.loads(request.content))
        done = {
            "model": MODEL,
            "response": "ok",
            "done": True,
            "done_reason": "stop",
            "eval_count": 1,
        }
        return httpx.Response(200, text=json.dumps(done))

    model = Ollama(transport=httpx.MockTransport(handle))
    assert asyncio.run(model.generate("What is shown?", image="aW1n")).text == "ok"
    assert bodies[-1]["images"] == ["aW1n"] and bodies[-1]["options"]["num_ctx"] == 4096
    asyncio.run(model.generate("Plain question"))
    assert "images" not in bodies[-1] and bodies[-1]["options"]["num_ctx"] == 2048
    for image, reasoning in [("", False), ("x" * 4_000_001, False), ("é", False), ("aW1n", True)]:
        with pytest.raises(ValueError):
            asyncio.run(model.generate("q", image=image, reasoning=reasoning))
    assert len(bodies) == 2


def test_conversation_uses_chat_and_warming_sends_no_text():
    calls = []

    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": MODEL_DIGEST}]})
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        done = {"model": MODEL, "done": True, "done_reason": "stop", "eval_count": 1}
        return httpx.Response(200, text=json.dumps({**done, "message": {"content": "1879"}}))

    model = Ollama(transport=httpx.MockTransport(handle))
    history = (("Who was Einstein?", "A physicist."),)
    answer = asyncio.run(model.generate("When was he born?", system="Brief", history=history))
    assert answer.text == "1879"
    path, body = calls[-1]
    assert path == "/api/chat" and "prompt" not in body
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    asyncio.run(model.warm())
    path, body = calls[-1]
    assert path == "/api/generate" and set(body) == {"model", "stream", "options"}
    assert body["options"]["num_ctx"] == 2048
    for extra in ({"history": (("x" * 3001, "y"),)}, {"history": history, "image": "aW1n"}):
        with pytest.raises(ValueError):
            asyncio.run(model.generate("q", **extra))
    refused = httpx.MockTransport(lambda _: httpx.Response(500))
    asyncio.run(Ollama(transport=refused).warm())


def test_the_model_is_told_the_date():
    assert dated("Hi.", datetime(2026, 12, 23, 18, 5)) == (
        "Hi. Today is Wednesday, 23 December 2026. The local time is 06:05 PM."
    )
