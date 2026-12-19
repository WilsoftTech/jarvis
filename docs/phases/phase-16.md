# Phase 16 · Voice in the desktop assistant

**Implementation · 100% complete** for single-turn English voice in the floating assistant, verified with generated audio. Physical microphone and speaker checks by the operator remain open.

Approved by the operator on 19 Dec 2026 from the [proposal](../proposals/voice-and-app-control.md), with its recommendations: voice first, and **Speak replies aloud** off by default. Application control (proposed Phase 17) has not started.

## Use

Prerequisites are those of [Phase 07](phase-07.md) (English Windows speech, microphone privacy for desktop apps) and [Phase 08](phase-08.md). Build and start the assistant as before:

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\desktop.ps1
```

1. Select **🎙 Talk** in the footer. The indicator turns red while the microphone is open: **opening**, **say “Hey Jarvis”**, then **speak now**.
2. Say **Jarvis** or **Hey Jarvis** alone, wait for **speak now**, then say one thing.
3. **hello**, **what time is it**, **what is the date** and **help** are answered on this PC and spoken. **cancel** ends the turn.
4. Anything else is a question. It appears in the question box, where you can correct it. Nothing is sent until you choose **Review** and then **Approve once**, exactly as for typed questions.
5. **■ Mute**, Esc, dismissing to the tray, **Emergency stop** and **Exit JARVIS** all close the microphone and stop speech at once.
6. **Speak replies aloud**, under the question box, reads each local Qwen answer (first 320 characters) through the default speakers. It is off at every start. Turning it off stops a reply being read.

Talk is available only while the panel is visible and ready for a question. The microphone never re-arms itself and never listens in the background. A spoken word is never an approval. Avoid secrets and private surroundings, as in Phase 07.

## Design

The Rust host owns the microphone state ([voice.rs](../../apps/desktop/src-tauri/src/voice.rs)). Each turn starts one `apps.backend.voice.pipe` worker ([pipe.py](../../apps/backend/voice/pipe.py)) with private pipes, the same isolation as the inference worker. The worker reuses the Phase 07 Windows speech adapter unchanged. Closing its stdin cancels the turn, which kills the speech child and releases the device. The worker also checks the shared emergency stop at start and while running.

The host chooses every request. The view can only ask for one turn, mute, read the state and set the speak toggle. Worker output is an allowlist of short lines (`stage`, `question`, `reply`, `notice`). Anything else closes the turn. Output from a muted, stopped or older turn is ignored. A dictated question only fills the box, so validation, the 30-second expiry and single-use approval stay in the Phase 08 session. The WebView has no microphone permission. See [ADR 018](../decisions/ADR-018.md).

The standalone voice panel from Phase 07 is unchanged.

## Verification

```powershell
uv run --locked --extra backend python -B -m pytest -q -W error tests/test_voice_pipe.py tests/test_security_audit.py
uv run --locked --extra backend python -B -m pytest -q -W error
cargo fmt --manifest-path apps/desktop/src-tauri/Cargo.toml --check
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked
# Opens a test window, uses generated audio and sends a synthetic question to local Ollama
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked -- --ignored --nocapture
uv run --locked --extra backend python -B -m scripts.bench_budgets
```

Use the Rust environment from [Phase 08](phase-08.md). Results on 19 Dec 2026, on the reference machine on mains power:

- **Offline Python, 23 new tests.** Questions returned for review and never spoken or sent to a model. Fixed commands answered and spoken. Wake phrase and confidence checks. Control characters refused. Text bounded to one line. Invalid requests refused before any device opens. Unknown speech results fail closed. Closing stdin cancels an open microphone. The shared stop refuses a turn and interrupts a running one within 250 ms. The static audit now includes the voice worker as an entry point. The full suite passed: 435 passed, 1 skipped.
- **Rust, 5 new unit tests.** Output protocol allowlist, one turn at a time, forged and late output ignored, mute shown as closing until the worker exits, unknown output closes the turn, and stop latched. All 11 unit tests passed.
- **Native, three consecutive passes of the integration test.** Windows speech recognized generated audio in the real assistant. "What time is it" was answered and rendered to memory. A dictated question filled the React question box, stayed unsent until **Review**, matched the transcript exactly and was denied. Mute while the wake recognizer ran and while speech rendered released the worker in 44–55 ms. The panel's **■ Mute** button and Esc each ended a turn with no result. With a voice turn open during an approved Qwen request, the tray emergency stop released the voice worker in 46–50 ms, and Talk was refused afterwards. Before that check waited for the device to open, a stop fired during interpreter start-up took 432 ms; no device was open by then.
- **Budgets.** All ten Phase 14 budgets passed (stop to quiet 67 ms, peak working set 429 MiB). The assistant opened its window in 30–40 ms warm (3.7 s on the first, cold start) and idled at 140 MiB for the host and 340 MiB for WebView2, with no voice worker running. A voice turn reached the wake prompt in 1.2–1.4 s, returned a transcript in 2.1–2.6 s and peaked near 40 MiB for the worker tree. PowerShell sampling is coarse and may miss short peaks.

## Open checks

- **Physical microphone and speakers.** Every automated check used generated audio and memory output. The operator should talk to the panel once, try Mute while listening and while a reply plays, and turn on **Speak replies aloud** for one answer. This also closes the open Phase 07 microphone check.
- **Recognition accuracy.** Dictation errors from Phase 07 remain. Review is the safeguard.
- **Release build.** The worker ships with the backend source, but no installer has been rebuilt or benchmarked since this phase.
- **Panel tour.** The new Talk step of the quick guide was not checked by hand.
