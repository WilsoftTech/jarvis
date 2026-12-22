# Phase 29 - Installed voice and release readiness

**Implementation 100% complete** for the test-signed candidate and automated
checks. Physical acceptance and independent review remain open. The operator
chose test signing only. Distribution is not approved.

## Candidate and rollback

The [release record](../releases/1.1.2.json) identifies the exact 1.1.2
installer built from 166ef0b with `scripts.build_release --version 1.1.2`
using the existing test certificate. This packages the Talk startup, quiet
speech and prompt fixes. Keep both installer directories and their staged
files intact. Rebuilding changes the evidence. See [ADR 031](../decisions/ADR-031.md).

From the trusted checkout with the prepared environment and local model,
verify both packages before launching the offline Windows Sandbox.
The runner first opens and closes its own dialog on a private desktop.
The guest installs and removes test copies. Networking, live microphone,
video and clipboard access are disabled.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_payload.py --staged --candidate 1.1.2
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1 -From 1.1.1 -To 1.1.2 -ReviewCandidate
```

The runner checks the report against the expected artifacts and ordered
checks. To repeat the comparison for this specific local run, use

```powershell
.venv\Scripts\python.exe -B -m scripts.review_release --candidate 1.1.2 --results build/release/results-ff97fcae-237b-4954-9f63-0cb142f8716c
```

Omitting `--candidate` from either Python command retains the Phase 25
pair. Keep raw guest logs local.

## Evidence on 22 December 2026

The [sanitized report](../releases/1.1.2.review.json) records 63/63 checks
in a fresh Windows 11 Sandbox. Both staged payloads matched 3,100 files
each. The guest verified installed files and signatures, model import,
denial, memory, emergency stop, upgrade, rollback and both uninstall modes.
It imported the test root and denied the separate TrustedPublisher import.
The local lifecycle report SHA-256 was
`c3a9513ba8b206c2596059be3aa3f06ff64ae9ba7e46bd49d5bccb935fa5f12e`.

The recovery probe required a disconnect notice without a draft. A second
explicit worker request used synthetic speech with peak 100 ms RMS of 240
and returned a question for review. It used the installed local model.

`scripts/ci.ps1 -Check All` passed dependency, lint, formatting, desktop
build and headless Edge checks. Desktop passed 14 tests and Rust passed
20 with the optional native test ignored. A test closed a pipe while its
watcher was reading. After fixing test teardown, `-Check Python` passed
687 tests with warnings treated as errors. One dependency-absence case
was skipped because the documents extra was installed.

## Physical acceptance

Use a separate standard Windows test account with WebView2 and a removable
microphone. Installation replaces that account's JARVIS. Verify the installer
against the release record first. Run the test installer, then import the
local model from the checkout in the same account.

```powershell
& "$env:LOCALAPPDATA\JARVIS\runtime\python.exe" -B -m apps.backend.voice.whisper import "$PWD\models\whisper\ggml-small.en-q5_1.bin"
```

1. Open JARVIS and press Talk. At the wake prompt say “Hey Jarvis, how
   many days are in a week?” Confirm capture ends before transcription,
   review the unsent question and discard it. Repeat quietly.
2. Start a new turn and disconnect the active microphone at the wake
   prompt. Require a safe notice, no draft and no automatic restart.
3. Reconnect or replace the device. Wait for Windows to select it.
   Confirm capture stays off until Talk is pressed. Repeat the question.
4. Check “Hey Jarvis, what time is it?” with speakers enabled, then try
   mute during a fresh turn. Confirm capture stops and no draft arrives.
5. Record the installer hash, date and pass or fail for each step. Omit
   audio, transcripts, device identifiers and personal paths.

For rollback, close JARVIS, uninstall while retaining data and install
the verified 1.1.1 package. Only choose data deletion for disposable test
data. Follow the [independent review checklist](phase-25.md#independent-reviewer-checklist)
with the new hashes and 63 checks. Automated results cannot approve release.
