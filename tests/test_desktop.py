"""Synthetic private pipes only. Never contact a running model."""

import asyncio
import io
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("httpx")
from apps.backend.desktop import answer


@pytest.mark.parametrize("line", [b"\n", b"bad\x00text\n", b"x" * 1025 + b"\n", b"x", b"\xff\n"])
def test_invalid_question_never_sent(line):
    with pytest.raises(ValueError):
        asyncio.run(answer(None, io.BytesIO(line)))


def test_private_reply_and_cancellation(capsys):
    async def exercise(cancel):
        read, write = os.pipe()
        with (
            os.fdopen(read, "rb", buffering=0) as reader,
            os.fdopen(write, "wb", buffering=0) as writer,
        ):
            writer.write("Synthetic é\n".encode())

            async def generate(prompt):
                assert prompt == "Synthetic é"
                if cancel:
                    writer.close()
                    await asyncio.Event().wait()
                return SimpleNamespace(text="Synthetic output", truncated=True)

            task = answer(SimpleNamespace(generate=generate), reader)
            if cancel:
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 2)
            else:
                assert await task == "Synthetic output\n[Output limit reached]"
                writer.close()
                await asyncio.sleep(0.05)

    asyncio.run(exercise(False))
    asyncio.run(exercise(True))
    assert capsys.readouterr() == ("", "")


def test_reviewed_local_time_skips_model(capsys):
    source = io.BytesIO(b"Could you tell me the current time?\n")
    result = asyncio.run(answer(None, source))
    assert result.startswith("The time is ")
    assert capsys.readouterr() == ("", "")
