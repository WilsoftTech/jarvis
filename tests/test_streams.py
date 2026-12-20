"""Private worker streams with in-memory pipes only."""

import asyncio
import subprocess
from unittest.mock import AsyncMock, Mock

import pytest

from apps.backend.realtime.sources import layouts, synthetic_commands


@pytest.fixture
def worker(monkeypatch):
    child = Mock(returncode=None)
    child.wait = AsyncMock()
    child.stdin.drain = AsyncMock()
    child.stdout.readline = AsyncMock()
    launch = AsyncMock(return_value=child)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setenv("SystemRoot", "Windows")
    monkeypatch.setenv("JARVIS_API_TOKEN", "synthetic")
    return launch, child


def test_private_command_stream_requests_new_audio_and_reaps_on_cancel(worker):
    launch, child = worker

    async def exercise():
        ready = b'{"ready":true}\n'
        lines = iter(
            [ready, b'{"text":"hello","confidence":1}', ready, b'{"text":"hello","confidence":0.1}']
        )
        blocked = asyncio.Event()

        async def read():
            line = next(lines, None)
            if line is None:
                blocked.set()
                await asyncio.Event().wait()
            return line

        child.stdout.readline.side_effect = read
        stream = synthetic_commands("hello")
        assert await anext(stream) == "hello"
        assert await anext(stream) == ""
        task = asyncio.create_task(anext(stream))
        await asyncio.wait_for(blocked.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())
    launch.assert_awaited_once()
    assert launch.call_args.args[-1] == "-CommandStream"
    assert "JARVIS_API_TOKEN" not in launch.call_args.kwargs["env"]
    assert [call.args for call in child.stdin.write.call_args_list] == [(b"hello\n",)] * 3
    child.kill.assert_called_once()
    child.wait.assert_awaited_once()


def test_interrupt_reaps_worker_while_producer_waits_for_consumer(worker):
    from contextlib import aclosing

    from apps.backend.realtime.engine import Engine, Source

    _, child = worker
    child.stdout.readline.side_effect = [b'{"ready":true}', b'{"text":"hello","confidence":1}']

    async def exercise():
        engine = Engine()
        queued = asyncio.Event()

        async def produce():
            async with aclosing(synthetic_commands("hello")) as stream:
                sample = engine.observe(Source.AUDIO, await anext(stream))
                queued.set()
                await engine.wait_removed(sample)

        task = engine.spawn(produce())
        await asyncio.wait_for(queued.wait(), 1)
        await engine.interrupt()
        assert task.cancelled()
        assert engine.latest(Source.AUDIO) is None

    asyncio.run(exercise())
    child.stdin.close.assert_called_once()
    child.kill.assert_called_once()
    child.wait.assert_awaited_once()


@pytest.mark.parametrize("phrase", ["microphone", "hello\nhelp", "", None])
def test_stream_rejects_unapproved_input_before_launch(worker, phrase):
    with pytest.raises(ValueError):
        asyncio.run(anext(synthetic_commands(phrase)))
    worker[0].assert_not_called()


def test_geometry_only_and_malformed_data_ends_worker(worker):
    launch, child = worker
    child.stdout.readline.side_effect = [
        b'{"displays":[{"x":-120,"y":0,"width":120,"height":80,"primary":false}]}',
        b'{"displays":[{"x":0,"y":0,"width":120,"height":80,"primary":true,"text":"private"}]}',
    ]

    async def exercise():
        stream = layouts()
        assert (await anext(stream))[0]["x"] == -120
        with pytest.raises(OSError, match="Invalid layout"):
            await anext(stream)

    asyncio.run(exercise())
    assert launch.call_args.args[-1].endswith("geometry.py")
    child.stdin.write.assert_called_with(b"displays\n")
    child.kill.assert_called_once()
    child.wait.assert_awaited_once()
