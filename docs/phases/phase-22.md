# Phase 22 - Voice and runtime reliability

**Implementation 100% complete** for desktop voice supervision and manual recovery.
Production acceptance remains open.

## Operator behavior

Press **Talk** once. Wait through **Opening microphone…** until the large
heading below the orb says **Say “Hey Jarvis”**. The cue is visual only.
Say the wake phrase and question together, or say just the name and wait
for **Speak now**. The microphone closes before Whisper transcribes. Review the draft
before sending. To cancel, use Mute, Esc or dismissal. Emergency stop stays
latched until restart.

If input fails, check the Windows default input and reconnect or replace the
device. Wait for the indicator to switch off, then press **Talk** again.
JARVIS never reopens the microphone automatically after a failed turn.

## Failure handling

An early generic audio error can occur before the microphone opens. A
fresh Windows worker stalled loading NumPy while its cancellation thread
waited on stdin. The development worker now imports the optional runtime
first. The same cold-start test then reached wake detection and local
transcription with synthetic buffers. This fix requires a new build for
packaged installations. Existing test installers remain unchanged.

If Windows cannot open or start capture, check the default input and desktop
microphone access. If capture stops delivering complete buffers, reconnect
the input and press Talk again. These notices contain no device names or
speech. Failed reads discard pending audio and never retry automatically.

**No speech detected** means the microphone delivered buffers but the
volume detector found no sustained phrase. Check the input volume and
wait for the wake prompt. **Wake phrase not recognized** means recognition
could not confirm the name. Try saying the name and question in one breath.

For quiet input the minimum starting RMS is now 100 on 16-bit samples,
with a floor of three times the quietest buffer. After three qualifying
buffers, speech continues down to 50 or twice the noise floor, whichever
is higher. A synthesized question with peak 100 ms RMS of 240 fell below
the old cutoff of 400. Both that sample and a louder version at 2,400
transcribed correctly in local tests. Real microphone performance still
depends on device gain and background noise.

The host allows 18 seconds for opening, 30 seconds each for wake, listening
and transcription, and 40 seconds for speech playback. A 120-second overall
limit covers repeated transitions. See [ADR 024](../decisions/ADR-024.md).
The worker verifies the optional model only for a listen request. Capture
requires complete 100 ms buffers of 3,200 bytes. Setup, read or cleanup
errors fail the turn. Pending results stay private until the worker exits
successfully and the output stream passes validation.

## Verification on Windows

The wake cue follow-up passed all eight heading checks across 442 × 640 and
380 × 540 in Edge. A disposable WebView2 build using generated audio showed
the opening, wake and transcription headings and filled the correct unsent
draft. The separate operator-started microphone check recognized the wake
phrase locally. The offline suite passed 680 Python, 14 desktop and 20 Rust
tests with one dependency-related skip and one optional native test ignored.

- `cargo fmt --check` and `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1`
  passed. Python passed 572 tests with one dependency-absence case skipped.
  Desktop passed 14 tests, Rust passed 20 with the opt-in native panel test
  ignored, and headless Edge reported zero failures.
- The operator pressed Talk in the development panel and confirmed that the
  correct question appeared after the microphone switched off. The check
  stopped at the draft and did not require a model answer.
  This preceded the final truncated-line guard, which has separate Rust coverage.
- Closing the worker input at the wake stage with generated speech ended
  the worker in 57 ms with no question. A new synthetic turn returned a question.
- Offline cases cover device setup and cleanup errors, invalid buffers, a
  replacement device, cancellation during model checks and transcription,
  stale and incomplete output, deadline boundaries and a blocked Windows
  process with an open input pipe.

## Runtime evidence on mains power

[Phase 23](phase-23.md) records the subsequent performance work and passing
measurements using sustained streams. The results below are the Phase 22 baseline.

Run `python -B -m scripts.bench_budgets` with the backend environment and
approved local Ollama models. The Phase 14 limits remain unchanged. Concurrent
audio here uses synthesized Windows speech. Reasoning latency includes the age
of its audio input. These numbers measure a separate workload from the Talk
check with Whisper.

The first run passed six of ten budgets. Shared stop took 106.2 ms against
250 ms. Four p95 measurements exceeded their limits.

| Path | First run (ms) | Final run (ms) | Limit (ms) |
|---|---:|---:|---:|
| Observation to action | 1,390.7 | 1,162.3 | 1,000 |
| Concurrent audio | 2,947.0 | 2,921.7 | 2,000 |
| Warm reasoning | 3,558.6 | 3,346.1 | 2,500 |
| Memory search | 513.7 | 503.8 | 500 |

A repeat measured memory search at 485.4 ms but lost the real-time group.
Running `python -B -m scripts.bench_realtime --model --runs 3 --seconds 20`
directly reproduced a missing action percentile in one run with zero deliveries.
Every interruption check held. Worst audio and reasoning p95 were 2,945.9
and 3,511.4 ms. The budget report now preserves independent measurements
while failing any metric missing from even one run.

The final run returned all ten measurements. The four latency failures above
still block acceptance. Shared stop took 108.4 ms. Interruption checks, process
memory, model residency, automation, toast delivery and idle CPU passed.

## Remaining checks

Physical unplug and replacement were simulated. To verify real recovery,
disconnect the active test microphone while listening, confirm no draft
appears and no capture restarts, then reconnect and explicitly start a new
turn. Repeat the runtime benchmarks on battery when available. The operator
chose the current power source for this run. No power settings were changed.
Independent review and a packaged build with these changes remain outstanding.
