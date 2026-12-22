# Phase 34 - Draft protection in the Windows test release

**Implementation 100% complete** for test packaging and automated checks.
Physical voice testing and independent approval remain open.

## Test the candidate

The [1.1.4 record](../releases/1.1.4.json) identifies the test installer
built from `3384d9f` with the existing JARVIS test certificate and the
1.1.3 rollback. The version override applies to the test build only.
Keep the original artifacts intact. Rebuilding produces new hashes.

From the prepared checkout, verify both staged payloads and the candidate
build including the approved local Whisper model.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_payload.py --candidate 1.1.4 --staged
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.4 --check-build
```

Use a separate standard Windows test account with WebView2. Run
`build/release/1.1.4/JARVIS_1.1.4_x64-setup.exe` in that account.
It replaces the account's JARVIS. Import the model into that account
and start the guide from an interactive PowerShell terminal.

```powershell
& "$env:LOCALAPPDATA\JARVIS\runtime\python.exe" -B -m apps.backend.voice.whisper import "$PWD\models\whisper\ggml-small.en-q5_1.bin"
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.4 --run
```

The [six voice checks](phase-30.md) are followed by two draft checks.
Use only the test phrases. **Keep draft** should preserve edits made
while the preview is open. **Use dictation** should replace the box.
Neither should start a review or task. All eight must pass for an
operator pass. Reports stay in the ignored build folder. Earlier
versions keep their six checks and the default remains 1.1.2.

For rollback, close JARVIS, uninstall while keeping data, and run the
verified 1.1.3 installer. Only select data deletion for disposable records.

## Automated checks

The isolated native test below uses the development WebView2 with
generated speech. It opens a test panel, checks the text at the Rust
review boundary and denies each review. Close any running JARVIS
instance first. Use the configured local Cargo toolchain and the
default desktop target directory so the worker can find the checkout.

```powershell
npm.cmd --prefix apps/desktop run build
$previous = $env:JARVIS_TEST_DRAFT_ONLY
try {
    $env:JARVIS_TEST_DRAFT_ONLY = '1'
    cargo.exe test --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml shell::native_test::desktop -- --ignored --nocapture --exact
} finally {
    $env:JARVIS_TEST_DRAFT_ONLY = $previous
}
```

The release runner checks a signed dialog on a private desktop, then
tests the installed panel in a fresh offline Windows Sandbox. The
guest has no audio input. Windows UI Automation enters synthetic text
and invokes Talk only in the test window. See [ADR 036](../decisions/ADR-036.md).

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1 -From 1.1.3 -To 1.1.4 -ReviewCandidate
```

## Evidence on 22 December 2026

The [sanitized report](../releases/1.1.4.review.json) records 71/71
checks in a fresh Windows 11 Sandbox. Both staged payloads matched 3,100
program files each. The guest verified the installed desktop against the
executable extracted from the pinned NSIS package, retained the typed
draft after the microphone notice, upgraded, rolled back and exercised
both uninstall options. The guest imported the test root and denied
the separate TrustedPublisher import. The raw local report SHA-256 was
`0caf02a80a751f761480f862af15a226691ada27ebe3b46028ec4a01bd3bc5f4`.

The Talk build check and installed check on a temporary layout passed.
The native draft-only test reached review with the expected text for
both choices and denied each. No physical microphone or speaker was used.

`scripts/ci.ps1 -Check All` passed dependency checks, Ruff, the desktop
build and headless Edge. Python passed 712 tests, desktop passed 16
and Rust passed 21. One Python dependency-absence case skipped because
the documents extra was installed. The optional native test is ignored
by default. Its draft-only path was run separately as described above.
