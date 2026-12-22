# Phase 35 · Direct Talk

**Implementation · 100% complete** in the development build.

## Using Talk

1. Press **Talk** and wait for **Speak now**. Ask one question. The meter follows the input level while listening. It does not measure recognition confidence.
2. Correct the question in the editor and choose **Review**. If a draft already exists, choose which text to keep. A fixed command such as “what time is it” still gets a local spoken response.
3. For wake filtering, check **Require “Hey Jarvis”** before Talk. Wait for the name prompt, say “Hey Jarvis” and wait for **Speak now**. Local Whisper also accepts the name and question together. This option resets when the app restarts.
4. **Mute**, dismissing the panel and emergency stop still end capture. A new turn always requires another press.

A rejected recognition with usable text or a fixed command can show a local preview for eight seconds. A rejected phrase never populates the editor. If the meter stays empty during speech, check the Windows default input, volume and microphone permissions. If a first word is missing, wait until the prompt changes from opening to listening. Whisper keeps up to 700 ms of available audio before speech crosses the threshold and estimates background level from up to two seconds of recent buffers. It cannot recover audio from before capture began.

## Local time

Direct Talk accepts “Hey Jarvis, what time is it?”, “What’s the current time?” and other common local clock requests. These play a spoken answer using the PC time. A typed or edited clock question still requires approval and uses **Speak replies aloud** for playback. The switch starts off. Questions about another city or time zone still go through review and may require information the local model lacks.

## Verification

- Ran `scripts/ci.ps1 -Check All` offline. Python passed 716 tests with one conditional skip because the documents extra is installed. Node passed 16 tests. Rust passed 22 with the interactive test excluded. Edge checks passed at 380 × 540 and 442 × 640, including both checkbox states, level display, preview clearing and draft isolation.
- Generated English speech exercised Windows recognition in memory and the pinned Whisper worker via `scripts.release_probe.synthetic_listen`. Whisper accepted a direct question and a combined wake and question. Wake mode rejected the same question without the name, emitting only feedback and a notice after transcription.
- Ran the native desktop test separately with `JARVIS_TEST_DRAFT_ONLY=1`. Both Keep draft and Use dictation reached review with the chosen text and were denied.
- Built with `scripts/desktop.ps1 -BuildOnly`. Ran `scripts.measure_view --seconds 6` in WebView2 with no model requests. Performance mode reported 0 idle draws per second with reduced and system motion. The six-second WebView2 CPU samples were 5.3% and 8.6% respectively. Balanced and Cinematic samples were 20.4% and 37.5%. These are short observations taken alongside other checks.

The local clock follow-up passed `scripts/ci.ps1 -Check Python` with 730 passing tests and one conditional skip. Generated speech for “What time is it?”, “Hey Jarvis, what time is it?” and “Tell me the current time” passed through Whisper and produced nonempty Windows speech in memory. Physical playback was not tested.

## Remaining checks

Physical microphone levels, real room noise, unplug and reconnect recovery, and independent review remain open. The Windows generated stream completed quickly and only reported zero levels. Whisper generated input produced nonzero levels. No installer was rebuilt. See [ADR 037](../decisions/ADR-037.md).
