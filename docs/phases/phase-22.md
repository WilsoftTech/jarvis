# Phase 22 - Voice and runtime reliability

**Implementation 100% complete** for desktop voice supervision and manual recovery.
Production acceptance remains open.

## Operator behavior

Press **Talk** once and wait for the wake prompt. Speak the wake phrase and
question. The microphone closes before Whisper transcribes. Review the draft
before sending. To cancel, use Mute, Esc or dismissal. Emergency stop stays
latched until restart.

If input fails, check the Windows default input and reconnect or replace the
device. Wait for the indicator to switch off, then press **Talk** again.
JARVIS never reopens the microphone automatically after a failed turn.

## Failure handling

The host allows 18 seconds for opening, 30 seconds each for wake, listening
and transcription, and 40 seconds for speech playback. A 120-second overall
limit covers repeated transitions. See [ADR 024](../decisions/ADR-024.md).
The worker verifies the optional model only for a listen request. Capture
requires complete 100 ms buffers of 3,200 bytes. Setup, read or cleanup
errors fail the turn. Pending results stay private until the worker exits
successfully and the output stream passes validation.

## Verification on Windows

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
