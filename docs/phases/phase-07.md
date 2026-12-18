# Phase 07 · Voice intelligence

**Implementation · 100% complete** for supervised, single-turn English voice exchanges.

## Prerequisites

Use interactive Windows with Tk, Windows PowerShell 5.1, the desktop System.Speech assembly, an English (United States) desktop recognizer and an English desktop voice. The command mode requires no model. For live input, check your default audio devices and Windows microphone privacy settings for desktop apps. If speech components are missing, review the English (United States) speech and text-to-speech options in Windows language settings. Setup does not download speech components or change privacy settings.

For optional AI questions, enable the existing backend extra and start Ollama with the approved Qwen3 model as described in the [README](../../README.md). The web server is unnecessary.

## One turn

```powershell
.\.venv\Scripts\python.exe -B -m apps.backend.voice
```

1. Choose **Enable microphone once · commands** or **Enable microphone once · local AI**. Avoid private surroundings and sensitive questions.
2. Wait for **Listening**, say **Jarvis** or **Hey Jarvis** alone, then pause until the second listening prompt. Each stage starts a separate local recognizer.
3. In command mode say **hello**, **what time is it**, **what is the date**, **help** or **cancel**. In local AI mode ask one question. Check the transcript carefully before selecting **Send reviewed question to local Ollama**. If incorrect, mute and start again.
4. The reply plays through the default audio device. **Mute / interrupt**, Esc with the panel focused, minimizing or closing stops the turn. A new exchange always requires another explicit activation.

Each recognition has an eight-second initial silence limit and a 16-second worker limit. Review expires after 30 seconds. Model generation has a 60-second limit. Synthesis is limited to 35 seconds. Replies from the model are shortened to at most 320 characters. When a turn expires, check device availability or try a shorter phrase.

## Verification

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_voice.py
.\.venv\Scripts\python.exe -B -m scripts.test_voice
.\.venv\Scripts\python.exe -B -m scripts.test_voice --model
# Optional audible check with permission
.\.venv\Scripts\python.exe -B -m scripts.test_voice --interrupt-speaker
```

The fixtures never open the microphone. Windows synthesized the wake phrase and time command in memory, recognized both and rendered the answer to memory. The model fixture also recognized a question about the days in a week, checked it against the expected transcript and rendered the local model answer. Other trial phrases were mistranscribed, including “France” as “friends”. Confidence thresholds cannot guarantee accuracy.

A brief default-output test cancelled the active playback process. After changing the Python subprocess adapter to asyncio, a silent native synthesis test verified cancellation again. A panel smoke check used a synthetic input adapter. Human speech, physical microphone quality, audible cutoff latency and noise tolerance remain unverified. See [ADR 009](../decisions/ADR-009.md).
