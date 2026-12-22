# Phase 30 - Guided Talk checks

**Implementation 100% complete** for the operator guide and file checks.
Physical observations and independent approval remain open. The candidate
is still test-signed.

## Run the checks

Use the trusted checkout and prepared Python environment. On the build
machine, verify the original 1.1.2 installer, desktop build output, staged
app and runtime, and local Whisper model before installation.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_talk.py --check-build
```

Follow the [test account and model setup](phase-29.md#physical-acceptance).
In that account, close other copies of JARVIS and run the following from
the checkout. The first command checks files only. The second repeats
the check and starts the guide.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_talk.py --check-installed
.venv\Scripts\python.exe -I -B scripts/check_talk.py --run
```

Open the installed JARVIS when prompted. Use the supplied test phrases.
Check normal and quiet dictation, disconnect, reconnect, spoken time and
mute. Discard the draft after each question. If capture continues
unexpectedly, mute or exit JARVIS. Quitting the guide alone cannot stop
the app. Reconnect any unplugged microphone before leaving.

Enter `pass`, `fail`, `skip` or `quit` in the terminal. Skipping disconnect
also skips reconnect. A failure takes priority over any skipped step.
The guide rechecks installed files before writing a new timestamped JSON
file under `build/`. Quit or a failed verification produces no completed
report. Keep the file local or delete it to discard the observations.
The guide saves no audio, transcripts, paths or device names.

Exit code 0 means the selected check passed. Only an interactive run with
six passes records an operator pass. Code 1 covers failed, incomplete,
cancelled or blocked checks. Code 2 indicates invalid use or redirected
input for an interactive run.

## Evidence and limits

[Phase 32](phase-32.md) corrected the installed file check. The guided
checker now uses the packaged executable digest for installations and
the retained executable digest for builds. Select 1.1.3 explicitly with
`--candidate 1.1.3`. The original commands still target 1.1.2.

The installer and manifest references come from [the tracked release
record](../releases/1.1.2.json). The desktop hash comes from the retained
1.1.2 release executable. A later build can overwrite that executable.
Use the original artifacts and a stable installation with trusted parent
directories. The installed check compares program files and the model.
The installer hash in its report identifies the reference package.
Signature trust and independent review remain separate.

On 22 December 2026 the build check passed. The interactive command
refused redirected input. Eleven synthetic tests exercised the guide
including changed files and interrupted sessions. The full
`scripts/ci.ps1 -Check Python` run passed lock, environment, dependency,
lint and formatting checks and 698 tests. One absence test skipped
because the documents extra was installed. No physical session was run.
