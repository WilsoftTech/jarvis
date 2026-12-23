"""One Windows speech child at a time. Only private pipes carry text."""

import asyncio
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path


class SpeechError(Exception):
    """The requested local device or speech service was unavailable."""


async def operate(
    mode: str,
    ready: Callable[[], None],
    *,
    text: str = "",
    fixture: str | None = None,
    on_level: Callable[[int], None] | None = None,
) -> dict:
    if mode not in {"standby", "wake", "command", "dictate", "speak", "render"}:
        raise ValueError("Unknown operation")
    request = {"mode": mode, "text": text}
    if mode in {"standby", "wake", "command", "dictate"}:
        if on_level is not None:
            request["meter"] = True
        request.update(input="microphone" if fixture is None else "fixture", text=fixture or "")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_name("speech.ps1")
    args = [
        str(shell),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "RemoteSigned",
        "-File",
        str(script),
    ]
    child = await asyncio.create_subprocess_exec(
        *args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        limit=16384,
        env={k: v for k, v in os.environ.items() if k.upper() != "JARVIS_API_TOKEN"},
    )
    try:
        deadline = 35 if mode in {"speak", "render"} else 16
        async with asyncio.timeout(deadline) as timer:
            child.stdin.write(json.dumps(request).encode("ascii") + b"\n")
            await child.stdin.drain()
            child.stdin.close()
            if json.loads(await child.stdout.readline()) != {"ready": True}:
                raise SpeechError
            ready()
            while True:
                result = json.loads(await child.stdout.readline())
                if mode == "standby" and result == {"waiting": True}:
                    # Only a completed wake read renews the deadline. Levels cannot mask a stall.
                    timer.reschedule(asyncio.get_running_loop().time() + deadline)
                    ready()
                    continue
                if not isinstance(result, dict) or "level" not in result:
                    break
                value = result["level"]
                if (
                    len(result) != 1
                    or on_level is None
                    or type(value) is not int
                    or not 0 <= value <= 100
                ):
                    raise SpeechError
                on_level(value)
            if await child.wait() or type(result) is not dict:
                raise SpeechError
            return result
    except (ValueError, OSError) as exc:
        raise SpeechError from exc
    finally:
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
            await child.wait()
