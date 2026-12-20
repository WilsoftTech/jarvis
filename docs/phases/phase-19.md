# Phase 19 · Local Whisper dictation

**Implementation · 100% complete** for dictated questions in the desktop assistant, transcribed offline by whisper.cpp. Verified with generated speech and the real microphone device. Recognition of the operator's own voice in the panel remains to be confirmed.

Approved by the operator on 20 Dec 2026 after Windows dictation misheard their questions, with the small.en quantized model. See [ADR 021](../decisions/ADR-021.md).

## Use

Install the optional extra and the pinned model once (about 190 MB from Hugging Face, checked against its SHA-256):

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1 -Backend -Voice
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\desktop.ps1
```

Then use **🎙 Talk** as in [Phase 16](phase-16.md). Say “Hey Jarvis” and pause, then ask one question after **speak now**. Or say it in one go: “Hey Jarvis, what time is it?”. The indicator changes to **Mic off · transcribing…** while the question is transcribed on this PC, then the question appears in the box for you to correct and **Review**. Time, date, hello, help and cancel still work.

To remove it, delete `models/whisper/` and sync without the extra. Turns then use Windows dictation again.

## Design

[whisper.py](../../apps/backend/voice/whisper.py) holds the pinned model, the checked download, the in-memory microphone read and the transcription. [pipe.py](../../apps/backend/voice/pipe.py) uses it for live dictation when the extra and model are present. The Rust host and view accept one new stage, `transcribing`. Everything else in the Phase 16 protocol, review and stop paths is unchanged.

## Verification

```powershell
uv lock --check
uv pip check
uv run --locked --extra backend --extra voice ruff check .
uv run --locked --extra backend --extra voice ruff format --check .
uv run --locked --extra backend --extra voice python -B -m pytest -q
cd apps/desktop; npm test; npm run build
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked
uv run --locked --extra backend --extra voice python -B -m scripts.check_view --out <folder>
```

Results on 20 Dec 2026:

- **Offline Python, 20 new tests.** Endpointing (no speech, preroll, one second of quiet, steady noise, the 15 s cap, cancellation), transcript cleanup (sound labels, control characters, missing scores), the encoder window, verified and refused downloads from local `file://` sources, retries, and the pipe: Whisper questions, local commands, unsure results and generated-audio checks. Full suite: 517 passed, 1 skipped.
- **Desktop.** 14 view tests, 16 Rust tests (one new for `transcribing`), the build, and every headless Edge view check including the new transcribing state at both window sizes.
- **Live model.** Generated speech for “How many days are in a week”, “What time is it”, “Open the budget spreadsheet” and “Remind me to call the bank tomorrow morning” was transcribed exactly. Two seconds of silence gave no text. With the fitted window, transcription took 1.4–2.2 s and the model loaded in 0.3–0.4 s on 8 threads. Peak worker memory was 382 MiB.
- **Live device.** The default microphone array opened in 42 ms and delivered 30 buffers in 3 s. Room noise (level 129–142) stayed below the speech threshold.
- **Qwen instructions.** Qwen was told it was a text assistant, so it answered a spoken “Can you hear me?” with “I'm not able to hear voices”, and it invented a weather forecast. The default system prompt in [inference.py](../../apps/backend/inference.py) now says spoken questions are transcribed locally and that it has no live information. Against local Qwen 3 1.7B it then confirmed it can hear, declined weather and news, and still answered “How many days are in a week?” and “What is the capital of France?”.
- **Wake phrase with the operator's voice.** Windows speech recognized it once in three tries. Whisper heard “Hey Jarvis.” in three of three direct attempts (0.40–0.79), and a combined “Hey Jarvis, what time is it?” in a live capture. Misses heard as “Hey Dennis”, “Hey, Davis” and “Hey, Yaviz”, and one turn failed only because the name was repeated three times. Greeting-aware matching now accepts the last two and repeats; “Dennis” stays refused. Prompts were tried and dropped (see ADR 021). 15 more offline tests cover wake matching, combined questions, blips, the stall limit and fresh options. Full suite: 545 passed, 1 skipped.
- **Download.** The pinned model was fetched, matched its size and SHA-256, and a rerun verified it without network access. On this network Python's first connections to Hugging Face were reset, so the fetch retries.

## Limits

- A full panel turn with the operator's voice after these wake changes is not yet confirmed.
- The 0.40 confidence cutoff, the speech threshold and the one-second pause are first heuristics.
- Installed releases do not bundle the model and keep Windows dictation.
- English only. Background speech during the read is transcribed too.
