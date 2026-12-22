# Phase 31 - Voice failure recovery

**Implementation 100% complete** for the development desktop and worker.
The test-signed 1.1.2 installer and its evidence remain unchanged.

## When a voice turn stops

| Last reported stage | Suggested action |
|---|---|
| Startup | Retry or reopen JARVIS if startup keeps failing. |
| Wake or listening | Check the selected Windows input before pressing Talk again. |
| Transcription | Press Talk for a shorter question or type it instead. |
| Playback | Check the selected Windows speaker output and volume. |

The suggestion describes the last stage the desktop saw. The cause can
also be a worker failure or a deadline. A failed turn cannot publish a
pending question. Mute and emergency stop still suppress late results.
If the control pipe breaks, the worker requests cancellation and never
reopens the microphone automatically. See [ADR 033](../decisions/ADR-033.md).

## Verification on 22 December 2026

`scripts/ci.ps1 -Check All` passed lock, dependency, Ruff, desktop build
and headless Edge checks. Python passed 700 tests with one dependency
absence case skipped. Desktop passed 14 tests and Rust passed 21 with
the optional native panel test ignored. Rust formatting was checked.

Synthetic read failures covered a broken and an already closed pipe.
Host tests exercised all active stages, private pending text and recovery
on a new turn. The checkout's `scripts.release_probe.recovery()` passed
with a simulated disconnect and generated quiet speech. Edge showed the
transcription notice with an empty draft at 442 by 640 and 380 by 540
using a stub host.

No new dependencies or rendering changes. A physical device session,
an updated installer and independent review remain open.
