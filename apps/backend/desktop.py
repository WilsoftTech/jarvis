"""One approved desktop question over private pipes. Closing stdin revokes the turn."""

import asyncio
import sys
from collections.abc import Awaitable
from datetime import datetime
from threading import Thread
from typing import BinaryIO

from . import eyes
from .inference import Answer, ModelUnavailable, Ollama, Provider, validate_prompt
from .voice.session import asks_local_time
from .voice.session import reply as local_reply


async def _text(work: Awaitable[str]) -> Answer:
    return Answer(await work, False, 0.0, 0)


async def answer(provider: Provider, source: BinaryIO, *, allow_capture: bool = True) -> str:
    line = source.readline(1026)
    if not line.endswith(b"\n"):
        raise ValueError
    question = line[:-1].decode("utf-8")
    validate_prompt(question)
    if not question.isprintable():
        raise ValueError
    if asks_local_time(question):
        return local_reply("what time is it", datetime.now())
    loop = asyncio.get_running_loop()
    look = eyes.asks_to_look(question)
    if look is not None:
        if not allow_capture:
            raise ModelUnavailable
        # The panel is excluded from capture, so this sees the window behind it.
        work = eyes.look(look, generate=provider.generate)
        generation = asyncio.create_task(_text(work))
    else:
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
    except (
        asyncio.CancelledError,
        ValueError,
        TimeoutError,
        ModelUnavailable,
        eyes.LookUnavailable,
        OSError,
    ):
        raise SystemExit(1) from None
