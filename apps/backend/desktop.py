"""One approved desktop question over private pipes. Closing stdin revokes the turn."""

import asyncio
import sys
from threading import Thread
from typing import BinaryIO

from .inference import ModelUnavailable, Ollama, Provider, validate_prompt


async def answer(provider: Provider, source: BinaryIO) -> str:
    line = source.readline(1026)
    if not line.endswith(b"\n"):
        raise ValueError
    question = line[:-1].decode("utf-8")
    validate_prompt(question)
    if not question.isprintable():
        raise ValueError
    loop = asyncio.get_running_loop()
    generation = asyncio.create_task(provider.generate(question))

    def watch() -> None:
        source.read(1)
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(generation.cancel)
            except RuntimeError:
                return

    Thread(target=watch, daemon=True).start()
    reply = await generation
    return reply.text + ("\n[Output limit reached]" if reply.truncated else "")


if __name__ == "__main__":
    try:
        response = asyncio.run(answer(Ollama(), sys.stdin.buffer.raw))
        sys.stdout.buffer.write(response.encode("utf-8"))
    except (asyncio.CancelledError, ValueError, TimeoutError, ModelUnavailable, OSError):
        raise SystemExit(1) from None
