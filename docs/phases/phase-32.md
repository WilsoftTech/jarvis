# Phase 32 - Windows voice recovery release

**Implementation 100% complete** for the test release and automated review.
Physical voice acceptance and independent approval remain open.

## Test 1.1.3

This test-signed package contains the Phase 31 voice changes from
`fbff83f`. The source version is unchanged. We used the test build
override `--version 1.1.3` and the existing JARVIS test certificate.
Keep the 1.1.2 rollback installer and both versions' retained desktop
executables. Rebuilding replaces local evidence.

From a trusted checkout with the prepared local toolchain, verify the
[release record](../releases/1.1.3.json), staged programs and Whisper model.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_payload.py --staged --candidate 1.1.3
.venv\Scripts\python.exe -I -B scripts/check_talk.py --check-build --candidate 1.1.3
```

Run `build/release/1.1.3/JARVIS_1.1.3_x64-setup.exe` only in a separate
standard Windows test account with WebView2. Installation replaces that
account's JARVIS. The model is separate. Use the existing local copy from
the checkout. The import writes to the test account's model directory.

```powershell
& "$env:LOCALAPPDATA\JARVIS\runtime\python.exe" -B -m apps.backend.voice.whisper import "$PWD\models\whisper\ggml-small.en-q5_1.bin"
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.3 --check-installed
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.3 --run
```

Follow the [six operator checks](phase-30.md). Only Talk opens the
microphone. The guide records observations locally and defaults to
1.1.2 when the candidate option is omitted. For rollback, exit JARVIS,
uninstall while keeping data and install the verified 1.1.2 package.
Delete data only when discarding the test account's disposable records.

## Reproduce the offline review

The runner checks both staged payloads before running the candidate
interpreter. It exercises a signed dialog on a private desktop and
performs the lifecycle tests in a fresh offline Windows Sandbox.
Audio input, video and clipboard sharing are disabled.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1 -From 1.1.2 -To 1.1.3 -ReviewCandidate
```

The original run stopped at the first desktop comparison. The NSIS
installer contains a different Tauri bundle marker from the build output.
We checked the two packaged files by decompressing the pinned installers'
solid LZMA streams in memory and hashing the full length-prefixed desktop
entries. The guest compares each installed file against that independent
reference before launch. See [ADR 034](../decisions/ADR-034.md).

Keep raw reports local. Record independent findings separately using
the [review checklist](phase-25.md#independent-reviewer-checklist) and
the 1.1.3 hashes. Automated evidence cannot authorize distribution.

## Evidence on 22 December 2026

The [sanitized report](../releases/1.1.3.review.json) records 69/69
checks in a fresh Windows 11 Sandbox. All 6,200 staged files matched.
The guest verified the desktop at five points, installed program files,
signatures, simulated control loss, quiet speech recovery, upgrade,
rollback, memory retention and both uninstall choices. It imported the
test root and denied the separate TrustedPublisher import. The local
lifecycle report SHA-256 was
`7385940839079513c3142c5850c3c12564e4c11ec38ed535a8a7a35a265b410f`.

Both Talk build checks passed. Temporary installations assembled from
the packaged executables, staged files and local model passed both
installed checks. No live microphone or speaker session ran.

`scripts/ci.ps1 -Check All` passed dependency, formatting, lint, desktop
build and headless Edge checks. Desktop passed 14 tests and Rust passed
21 with the optional native test ignored. After the digest correction
`scripts/ci.ps1 -Check Python` passed 707 tests with one absence test
skipped because the documents extra was installed.
