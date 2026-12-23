# Phase 35 · Direct Talk

**Implementation · 100% complete** in the development build.

## Using Talk

1. Press **Talk** and wait for **Speak now**. Ask one question. The meter follows the input level while listening. It does not measure recognition confidence.
2. Talk answers aloud immediately after recognition and local processing. Pressing Talk allows one question to local Qwen without a separate review. Typed drafts stay untouched. Use the keyboard for reviewed requests or app actions. A fixed command such as “what time is it” still gets a local spoken response.
3. For wake filtering, check **Require “Hey Jarvis”** before Talk. Wait for the name prompt, say “Hey Jarvis” and wait for **Speak now**. Local Whisper also accepts the name and question together. This option resets when the app restarts.
4. **Mute**, dismissing the panel and emergency stop still end capture. A new turn always requires another press unless hands-free mode is on (see below).

Recognized speech, including a rejected attempt with usable text, can show a local preview for eight seconds. A rejected phrase never populates the editor. If the meter stays empty during speech, check the Windows default input, volume and microphone permissions. If a first word is missing, wait until the prompt changes from opening to listening. Whisper keeps up to 700 ms of available audio before speech crosses the threshold and estimates background level from up to two seconds of recent buffers. It cannot recover audio from before capture began.

## Local time

Direct Talk accepts “Hey Jarvis, what time is it?”, “What’s the current time?” and other common local clock requests. These play a spoken answer using the PC time. A typed or edited clock question still requires approval and uses **Read typed replies** for playback. The switch starts off. Questions about another city or time zone go to the local model and may require information the local model lacks.

## Verification

- Ran `scripts/ci.ps1 -Check All` offline. Python passed 716 tests with one conditional skip because the documents extra is installed. Node passed 16 tests. Rust passed 22 with the interactive test excluded. Edge checks passed at 380 × 540 and 442 × 640, including both checkbox states, level display, preview clearing and draft isolation.
- Generated English speech exercised Windows recognition in memory and the pinned Whisper worker via `scripts.release_probe.synthetic_listen`. Whisper accepted a direct question and a combined wake and question. Wake mode rejected the same question without the name, emitting only feedback and a notice after transcription.
- Ran the native desktop test separately with `JARVIS_TEST_DRAFT_ONLY=1`. Both Keep draft and Use dictation reached review with the chosen text and were denied.
- Built with `scripts/desktop.ps1 -BuildOnly`. Ran `scripts.measure_view --seconds 6` in WebView2 with no model requests. Performance mode reported 0 idle draws per second with reduced and system motion. The six-second WebView2 CPU samples were 5.3% and 8.6% respectively. Balanced and Cinematic samples were 20.4% and 37.5%. These are short observations taken alongside other checks.

The local clock follow-up passed `scripts/ci.ps1 -Check Python` with 730 passing tests and one conditional skip. Generated speech for “What time is it?”, “Hey Jarvis, what time is it?” and “Tell me the current time” passed through Whisper and produced nonempty Windows speech in memory. Physical playback was not tested.

## Direct conversation follow-up

The voice worker now handles the local answer in the same cancellable turn. During mic-off processing it allows up to 27 seconds total for transcription and generation before the host deadline. Spoken replies are bounded to 320 characters and 1,024 UTF-8 bytes. The editor and task system receive no prompt. The previous draft tests cover the legacy dictation protocol.

The follow-up passed `scripts/ci.ps1 -Check All` with 735 Python tests, 16 Node tests, 22 Rust tests and both Edge window sizes. The same conditional Python skip and interactive Rust exclusion apply.

Generated “How many days are there in a week?” went through Whisper, local Qwen and Windows synthesis in memory in both direct and wake modes. Both returned “There are 7 days in a week.” Neither emitted a question for review. The interactive WebView2 measurement above predates the conversation changes. The running instance was left open at operator request, preventing a new exclusive measurement.

## Hands-free follow-up

Choose **Enable “Hey Jarvis”** on the home screen for automatic listening now and on future launches. For one session, open **Settings** and check **Hands-free this session** under Voice. Say “Hey Jarvis”, wait for “Yes?”, then ask one question. JARVIS answers aloud and listens for the name again. It keeps listening after you dismiss the panel to the tray, where the tooltip shows **Hands-free on**. Say “stop listening”, press Esc or **Mute** in the panel, clear the checkbox, or choose **Mute microphone and stop hands-free** from the tray menu to end it. Emergency stop and exit end it too. To disable future starts, clear **Start hands-free on launch** in Settings. Mute ends the current session only. While it is on, the typed editor and Talk options are hidden and typed tasks cannot start. Since [Phase 37](phase-37.md), spoken app tasks can.

Windows speech accepts only the full wake phrase and compares it against other greetings. The meter follows sound level during standby and the question. See [ADR 046](../decisions/ADR-046.md). Local Whisper, when installed, handles only the question. Rejected sounds produce no text or preview. A failed read or unexpected output ends the mode, and you turn it on again from Settings. See [ADR 039](../decisions/ADR-039.md).

The follow-up passed `scripts/ci.ps1 -Check All` with 744 Python tests, 16 Node tests, 23 Rust tests and the hands-free view checks at both Edge window sizes. The same conditional Python skip and interactive Rust exclusion apply. Fake-speech tests cover rearming, “stop listening”, cancel, fixed commands, a failed wake, stdin cancellation and standby deadline renewal. Host tests cover dismissal survival, watchdog renewal, mute, stop and closing on content events. Generated “Hey Jarvis” passed the real Windows standby grammar in memory, and generated “Open my files” returned no text. Physical microphone use, false wakes in a real room, tray behavior over a long session and the host refusal of tasks during hands-free are untested. No installer was rebuilt.

## Automatic hands-free startup

**Implementation · 100% complete** in the development build. [ADR 043](../decisions/ADR-043.md) covers opt-in and recovery. The wake screen shows examples for local time, one-window vision and registered app tasks. The last two still require their existing model and registration setup as applicable.

The offline suite covered the startup preference, a rejected start, an unavailable host, emergency stop and a prior voice turn. The Edge host stub checked the home button and wake instructions at both panel sizes. WebView2 measurements covered idle rendering, without opening a microphone.

## Wake sensitivity and live input

**Implementation · 100% complete** in the development build. The meter shows device input, not recognition confidence. Wait for **Speak now** before asking. If the meter stays flat, check Windows input selection, mute, volume and microphone access. Close and reopen hands-free after changing devices.

A live grammar probe measured a wake candidate at 0.326. The old threshold was 0.75. The updated Windows adapter accepted two generated “Hey Jarvis” samples and rejected seven other samples, including “Jarvis”, “Hey James” and “Hey Travis”. A separate scripted test exercised two generated wakes, a local Qwen arithmetic answer, rearming and spoken stop using in-memory playback. Edge checked the meter at both panel sizes. The development app reopened with the saved preference and reached microphone standby without a click.

## Remaining checks

Real room noise, unplug and reconnect recovery, and independent review remain open. The Windows generated stream completed quickly and only reported zero levels. Whisper generated input produced nonzero levels. No installer was rebuilt. See [ADR 037](../decisions/ADR-037.md).
