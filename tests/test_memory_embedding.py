"""Offline tests for the pinned embedding adapter. Mock transport, no Ollama service."""

import json

import pytest

httpx = pytest.importorskip("httpx")

from apps.backend.memory import embedding
from apps.backend.memory.embedding import (
    DIMENSIONS,
    MODEL,
    MODEL_DIGEST,
    QUERY_INSTRUCTION,
    OllamaEmbedder,
)
from apps.backend.memory.store import EmbeddingUnavailable, MemoryStore, Origin, Scope

TAGS = {"models": [{"name": MODEL, "digest": MODEL_DIGEST}]}


class Server:
    def __init__(self, tags=TAGS, reply=None, status=200):
        self.tags = tags
        self.reply = reply
        self.status = status
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        assert request.url.host == "127.0.0.1" and request.url.port == 11434
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=self.tags)
        body = json.loads(request.content)
        if self.reply is not None:
            return httpx.Response(self.status, json=self.reply(body))
        vectors = [[float(len(text) % 7 + 1)] + [0.5] * (DIMENSIONS - 1) for text in body["input"]]
        return httpx.Response(self.status, json={"model": MODEL, "embeddings": vectors})

    def embeds(self):
        return [json.loads(r.content) for r in self.requests if r.url.path == "/api/embed"]


def make(server):
    return OllamaEmbedder(transport=httpx.MockTransport(server))


def test_checks_digest_once_then_embeds_in_batches():
    server = Server()
    embedder = make(server)
    vectors = embedder.embed([f"text {i}" for i in range(40)])
    assert len(vectors) == 40 and all(len(vector) == DIMENSIONS for vector in vectors)
    assert [len(body["input"]) for body in server.embeds()] == [32, 8]
    assert all(body["model"] == MODEL for body in server.embeds())
    embedder.embed(["again"])
    assert sum(r.url.path == "/api/tags" for r in server.requests) == 1


def test_query_carries_instruction_and_passages_do_not():
    server = Server()
    embedder = make(server)
    embedder.embed(["Use metric units"])
    embedder.embed_query("which units")
    first, second = server.embeds()
    assert first["input"] == ["Use metric units"]
    assert second["input"] == [QUERY_INSTRUCTION + "which units"]


def test_unpinned_model_receives_no_text():
    server = Server(tags={"models": [{"name": MODEL, "digest": "0" * 64}]})
    with pytest.raises(EmbeddingUnavailable):
        make(server).embed(["private text"])
    assert server.embeds() == []


@pytest.mark.parametrize(
    "reply",
    [
        lambda body: {"model": "other", "embeddings": [[0.1] * DIMENSIONS]},
        lambda body: {"model": MODEL, "embeddings": [[0.1] * 8]},
        lambda body: {"model": MODEL, "embeddings": []},
        lambda body: {"model": MODEL},
        lambda body: ["not", "an", "object"],
        lambda body: {"error": "failed"},
    ],
)
def test_rejects_malformed_responses(reply):
    with pytest.raises(EmbeddingUnavailable):
        make(Server(reply=reply)).embed(["text"])


def test_rejects_errors_oversize_and_bad_input(monkeypatch):
    with pytest.raises(EmbeddingUnavailable):
        make(Server(status=500)).embed(["text"])

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(EmbeddingUnavailable):
        OllamaEmbedder(transport=httpx.MockTransport(refuse)).embed(["text"])
    monkeypatch.setattr(embedding, "MAX_RESPONSE_BYTES", 100)
    with pytest.raises(EmbeddingUnavailable):
        make(Server()).embed(["text"])
    for bad in (["x" * 501], [""], [None]):
        with pytest.raises(EmbeddingUnavailable):
            make(Server()).embed(bad)
    with pytest.raises(EmbeddingUnavailable):
        make(Server()).embed_query("x" * 201)


def test_store_uses_adapter_and_falls_back_when_unavailable(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3", embedder=make(Server()))
    saved = store.remember(Scope.PREFERENCE, "Use metric units", origin=Origin.OPERATOR)
    assert store.derived(saved.id) == (1, 1)

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    offline = MemoryStore(
        tmp_path / "memory.sqlite3", embedder=OllamaEmbedder(transport=httpx.MockTransport(refuse))
    )
    later = offline.remember(Scope.PREFERENCE, "Short answers", origin=Origin.OPERATOR)
    assert offline.derived(later.id) == (1, 0)
    assert [hit.method for hit in offline.view(Scope.PREFERENCE).search("metric")] == ["lexical"]
