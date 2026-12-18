"""Offline speech fixture. Never uses a microphone. Optional speaker and model checks."""

import argparse
import asyncio

from apps.backend.voice.session import Session, Stage
from apps.backend.voice.windows import operate


async def exercise(playback: bool, model: bool) -> None:
    stages = []
    spoken = []
    began = asyncio.Event()

    async def speech(mode, ready, *, text=""):
        if mode == "speak":
            spoken.append(text)
            if playback:

                def speaking():
                    ready()
                    began.set()

                return await operate("speak", speaking, text=text)
            return await operate("render", ready, text=text)
        phrase = {
            "wake": "Hey Jarvis",
            "command": "what time is it",
            "dictate": "How many days are in a week",
        }[mode]
        return await operate(mode, ready, fixture=phrase)

    session = Session(stages.append, speech=speech)
    task = session.listen()
    if playback:
        async with asyncio.timeout(30):
            await began.wait()
            await asyncio.sleep(0.45)
        if task.done() or session.stage != Stage.SPEAK:
            raise AssertionError("No active reply")
        session.mute()
        await asyncio.gather(task, return_exceptions=True)
        if not task.cancelled() or session.stage != Stage.MUTED:
            raise AssertionError("Interruption failed")
        print("Playback worker cancelled and reaped. Session muted.")
        return

    if (
        await task != "Reply finished."
        or len(spoken) != 1
        or not spoken[0].startswith("The time is")
    ):
        raise AssertionError("Spoken time exchange failed")
    if stages != [
        Stage.START,
        Stage.WAKE,
        Stage.NEXT,
        Stage.COMMAND,
        Stage.PLAY,
        Stage.SPEAK,
        Stage.MUTED,
    ]:
        raise AssertionError("Unexpected speech lifecycle")
    print("Synthetic wake and time request recognized. Reply rendered to memory.")
    # Cancel a second native synthesis immediately after readiness, without speakers.
    started = asyncio.Event()
    render = asyncio.create_task(operate("render", started.set, text="Test interruption. " * 25))
    await asyncio.wait_for(started.wait(), 10)
    render.cancel()
    await asyncio.gather(render, return_exceptions=True)
    if not render.cancelled():
        raise AssertionError("Native render was not interrupted")
    print("Native in-memory synthesis interrupted.")
    if model:

        async def approve(question):
            return question.strip(" ?.").lower() == "how many days are in a week"

        if await session.listen(approve) != "Reply finished." or len(spoken) != 2:
            raise AssertionError("Local question was not recognized or completed")
        print("Synthetic dictation, reviewed local Ollama exchange and speech rendering verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--interrupt-speaker", action="store_true")
    group.add_argument("--model", action="store_true")
    options = parser.parse_args()
    asyncio.run(exercise(options.interrupt_speaker, options.model))
