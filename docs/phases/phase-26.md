# Phase 26 - Windows signing workflow

**Implementation 100% complete** for the offline workflow. No production
key was used and no timestamp service was contacted.

## Repeat the offline checks

From a prepared Windows checkout with the Windows SDK installed, use the
synthetic thumbprint and reserved example domain below. The plan checks
argument syntax and finds SignTool. It exits before certificate lookup,
staging, signing or network access.

```powershell
.venv\Scripts\python.exe -B -m scripts.build_release --plan-production --thumbprint 1111111111111111111111111111111111111111 --timestamp-url https://timestamp.example.invalid
.venv\Scripts\python.exe -B -m pytest -q tests/test_release_signing.py
.venv\Scripts\python.exe -B -m scripts.review_release --preflight
```

## Evidence

- The plan reported source version 1.1.0. The Phase 25 preflight confirmed
  the recorded 1.1.1 test candidate and 1.1.0 rollback files still match.
- The 25 offline signing tests cover invalid inputs, private file copies,
  directory collisions, a dirty checkout, verification failures, warnings
  and the uninstaller completion check.
- A separate local packaging probe used a disposable copy of the debug
  executable. A recorder replaced certificate lookup, signing and verification
  commands in the callback. Tauri and NSIS routed eight files through it,
  including five plug-in DLLs, the desktop executable, a temporary uninstaller
  and the final installer. The probe confirmed callback order and routing.
- Offline CI passed dependency checks, lint and formatting. Python passed
  645 tests with one skipped because the documents extra was present.
  Desktop passed 14 and Rust passed 20 with one optional native test ignored.
  The headless Edge checks reported zero failures.

## Live release gate

The live mode, `--sign-production`, requires separate approval. Review the
source version, exact certificate thumbprint and HTTPS timestamp service
before authorizing it. The builder requires a clean checkout and unused
directories in `build/production/`. It rejects `--allow-dirty` and version
overrides. See [ADR 028](../decisions/ADR-028.md) for verification details.

Real certificate selection, private key access, timestamp availability
and public trust remain unverified. Check the exact signed package and
installed files on clean Windows without importing a test root. Repeat
installation, upgrade, rollback and removal, then obtain independent review
of the new hashes. Physical microphone replacement remains deferred.
Publication requires separate approval.
