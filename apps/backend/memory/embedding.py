"""Local embeddings from one pinned Ollama model. Requires the backend extra for HTTPX.

Loopback only, no redirects, proxies or downloads. The model and digest are checked before
any text is sent. Responses are validated by the store as untrusted vectors.
"""

import json
from collections.abc import Sequence

import httpx

from .store import MAX_QUERY, MAX_TEXT, EmbeddingUnavailable

MODEL = "qwen3-embedding:0.6b"
MODEL_DIGEST = "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
DIMENSIONS = 1024
MAX_BATCH = 32
MAX_RESPONSE_BYTES = 4_000_000
DEADLINE_SECONDS = 60
# Qwen3 embedding expects an instruction on queries and none on stored passages.
QUERY_INSTRUCTION = (
    "Instruct: Given a question about the user's saved preferences or task history, "
    "retrieve the saved record that answers it\nQuery: "
)


class OllamaEmbedder:
    model = MODEL

    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self.transport = transport
        self._verified = False

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url="http://127.0.0.1:11434",
            trust_env=False,
            follow_redirects=False,
            transport=self.transport,
            timeout=httpx.Timeout(DEADLINE_SECONDS, connect=3),
        )

    def _request(self, inputs: list[str]) -> list[Sequence[float]]:
        if not 1 <= len(inputs) <= MAX_BATCH or any(
            type(item) is not str or not item for item in inputs
        ):
            raise EmbeddingUnavailable
        try:
            with self._client() as client:
                if not self._verified:
                    tags = client.get("/api/tags")
                    tags.raise_for_status()
                    if not any(
                        item.get("name") == MODEL and item.get("digest") == MODEL_DIGEST
                        for item in tags.json()["models"]
                    ):
                        raise EmbeddingUnavailable
                    self._verified = True
                response = client.post(
                    "/api/embed", json={"model": MODEL, "input": inputs, "truncate": True}
                )
                response.raise_for_status()
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise EmbeddingUnavailable
                body = json.loads(response.content)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise EmbeddingUnavailable from None
        if type(body) is not dict or body.get("model") != MODEL:
            raise EmbeddingUnavailable
        vectors = body.get("embeddings")
        if (
            type(vectors) is not list
            or len(vectors) != len(inputs)
            or any(type(vector) is not list or len(vector) != DIMENSIONS for vector in vectors)
        ):
            raise EmbeddingUnavailable
        return vectors

    def embed(self, texts: Sequence[str]) -> list[Sequence[float]]:
        texts = list(texts)
        if any(type(text) is not str or len(text) > MAX_TEXT for text in texts):
            raise EmbeddingUnavailable
        vectors: list[Sequence[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            vectors.extend(self._request(texts[start : start + MAX_BATCH]))
        return vectors

    def embed_query(self, query: str) -> Sequence[float]:
        if type(query) is not str or len(query) > MAX_QUERY:
            raise EmbeddingUnavailable
        return self._request([QUERY_INSTRUCTION + query])[0]
