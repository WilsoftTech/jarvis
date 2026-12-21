# Phase 27 - Windows packaging callbacks

**Implementation 100% complete** for offline callback verification.

## Reproduce

Use a prepared Windows x64 checkout with the locked desktop tools,
a built frontend, the unsigned `build/ci/target/debug/jarvis-desktop.exe`
from the installer smoke build and Tauri's cached NSIS 3.13 and
nsis_tauri_utils 0.6.1. Keep the machine offline during the check.
The probe checks for cached tools before launching Tauri. Missing inputs
stop the check. Provision them separately with approval.

```powershell
./scripts/ci.ps1 -Check Python
./scripts/ci.ps1 -Check Signing
.venv\Scripts\python.exe -B -m scripts.review_release --preflight
```

The optional Signing check copies the unsigned desktop into a temporary
release layout under `build/ci`. It runs Tauri and NSIS with a recorder
that checks certificate lookup, signing and verification command order
without executing those commands. The temporary output is discarded.
No release installer is created for distribution.

## Evidence

The probe observed the desktop, NSISdl, StartMenu, System, nsDialogs,
nsis_tauri_utils, the temporary uninstaller and the versioned installer.
All eight callbacks passed. Offline dependency, lint and formatting checks
passed. Python passed 654 tests with one skip for the installed documents
extra. Tests cover each missing NSIS callback, wrong paths, duplicate
requests, failed verification and absent cache files. The recorded 1.1.0
and 1.1.1 test artifacts still match.

See [ADR 029](../decisions/ADR-029.md) for the production checks.
The probe cannot verify a real key, timestamp, public trust or installed
files. Live signing, clean Windows lifecycle verification and independent
release approval remain open. Physical microphone replacement is deferred.
