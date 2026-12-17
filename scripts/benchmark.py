"""Local, synthetic single-turn benchmark. Run from the project root with -m."""

import asyncio
import json
from time import perf_counter

import httpx

from apps.backend.inference import MODEL, ModelUnavailable, Ollama


async def benchmark() -> None:
    model = Ollama()
    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False) as client:

        async def memory():
            response = await client.get("/api/ps")
            response.raise_for_status()
            return next(
                (item["size"] for item in response.json()["models"] if item["name"] == MODEL), 0
            )

        for question, expected in [
            ("What is 17 plus 25? Reply with the number only.", "42"),
            ("What is 9 times 8? Reply with the number only.", "72"),
            ("A box has 12 pens. I take out 5. How many remain? Reply with the number only.", "7"),
        ]:
            loaded = bool(await memory())
            start = perf_counter()
            result = await model.generate(question)
            elapsed = perf_counter() - start
            print(
                json.dumps(
                    {
                        "loaded_before": loaded,
                        "exact_match": result.text == expected,
                        "first_token_s": round(result.first_token_seconds, 3),
                        "elapsed_s": round(elapsed, 3),
                        "tokens": result.tokens,
                        "model_mib_after": round(await memory() / 2**20),
                    }
                ),
                flush=True,
            )

        start = perf_counter()
        result = await model.generate("Explain the water cycle in five sentences.")
        elapsed = perf_counter() - start
        print(
            json.dumps(
                {
                    "first_token_s": round(result.first_token_seconds, 3),
                    "elapsed_s": round(elapsed, 3),
                    "tokens": result.tokens,
                    "tokens_per_second_including_load": round(result.tokens / elapsed, 2),
                    "truncated": result.truncated,
                }
            )
        )
        start = perf_counter()
        result = await model.generate(
            "What is 17 plus 25? Reply with the number only.", reasoning=True
        )
        print(
            json.dumps(
                {
                    "reasoning": True,
                    "exact_match": result.text == "42",
                    "elapsed_s": round(perf_counter() - start, 3),
                    "tokens": result.tokens,
                }
            )
        )


if __name__ == "__main__":
    try:
        asyncio.run(benchmark())
    except (ModelUnavailable, TimeoutError, httpx.HTTPError):
        raise SystemExit(
            "Local benchmark unavailable. Check Ollama and model availability."
        ) from None
