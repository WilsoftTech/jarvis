import asyncio
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from .. import emergency
from ..inference import Answer, ModelUnavailable, Provider, validate_prompt


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str
    reasoning: StrictBool = False


async def _connected_answer(request: Request, provider: Provider, question: Question) -> Answer:
    generation = asyncio.create_task(
        provider.generate(question.prompt, reasoning=question.reasoning)
    )
    try:
        while not generation.done():
            if emergency.active():
                raise HTTPException(503, "Emergency stop is active")
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            await asyncio.wait({generation}, timeout=0.1)
        return generation.result()
    finally:
        if not generation.done():
            generation.cancel()
        await asyncio.gather(generation, return_exceptions=True)


def private_routes(token: str, provider: Provider) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    busy = asyncio.Lock()

    @router.post("/ask")
    async def ask(request: Request, response: Response):
        # Authenticate before consuming any user input. Never reflect validation details.
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or not secrets.compare_digest(
            headers[0].encode("latin-1"), b"Bearer " + token.encode("ascii")
        ):
            raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Expected JSON")
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 8192:
                        raise HTTPException(413, "Request too large")
                    body.extend(chunk)
        except TimeoutError:
            raise HTTPException(408, "Request timed out") from None
        try:
            question = Question.model_validate_json(body)
            validate_prompt(question.prompt)
        except (ValidationError, ValueError):
            raise HTTPException(422, "Invalid prompt") from None
        if emergency.active():
            raise HTTPException(503, "Emergency stop is active")
        if busy.locked():
            raise HTTPException(429, "Generation busy")
        try:
            async with busy:
                answer = await _connected_answer(request, provider, question)
        except ModelUnavailable:
            raise HTTPException(503, "Local model unavailable") from None
        except TimeoutError:
            raise HTTPException(504, "Generation timed out") from None
        response.headers["Cache-Control"] = "no-store"
        return {"answer": answer.text, "truncated": answer.truncated}

    return router
