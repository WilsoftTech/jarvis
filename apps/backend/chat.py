"""Interactive, stateless local console. Ctrl+C closes the active model stream."""

import asyncio
import unicodedata

from . import emergency
from .inference import ModelUnavailable, Ollama


async def chat() -> None:
    provider = Ollama()
    print("JARVIS | Independent turns. /think for a longer answer, /exit to leave, Ctrl+C to stop.")
    while True:
        try:
            prompt = input("You> ")
        except EOFError:
            return
        if prompt.strip() == "/exit":
            return
        try:
            answer = await emergency.guarded(
                provider.generate(
                    prompt.removeprefix("/think "), reasoning=prompt.startswith("/think ")
                )
            )
        except emergency.EmergencyActive:
            print(emergency.MESSAGE)
            return
        except ModelUnavailable:
            print("Local model unavailable. Check Ollama and the approved Qwen3 model.")
        except TimeoutError:
            print("Generation timed out.")
        except ValueError:
            print("Enter 1 to 1024 UTF-8 bytes of nonblank text.")
        else:
            # Keep model-supplied terminal control sequences out of the console.
            safe = "".join(
                c for c in answer.text if c in "\n\t" or unicodedata.category(c)[0] != "C"
            )
            print("JARVIS>", safe, "[output limit]" if answer.truncated else "")


if __name__ == "__main__":
    try:
        asyncio.run(chat())
    except KeyboardInterrupt:
        print("\nStopped.")
