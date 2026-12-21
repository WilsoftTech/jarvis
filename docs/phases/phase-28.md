# Phase 28 - Offline payload verification

**Implementation 100% complete** for checkout-side verification of program files.

## Reproduce

Use a trusted checkout and its prepared Python environment. Keep the inspected
directories stationary during the scan. The first command checks both packages
against the [tracked record](../releases/1.1.1.json) and then scans both stages.
The second demonstrates how to inspect one directory using the candidate's
expected version and manifest SHA-256.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_payload.py --staged
.venv\Scripts\python.exe -I -B scripts/check_payload.py --payload build/release/stage/1.1.1 --version 1.1.1 --manifest-sha256 b172e3c6853a48950105ba7e319b50bc6408225f77f6ba3db2e430a0f5acf60d
./scripts/ci.ps1 -Check Python
```

For an installed copy, point `--payload` at the directory containing `app`
and `runtime`. Obtain the correct version and digest independently. Never
derive the expected digest from the inspected copy. Exit code 0 means all
requested payloads matched. Code 1 indicates a failed check and code 2
indicates a usage error. No command installs or repairs the payload.

## Evidence and limits

Both real stages matched, with 3,098 files in 1.1.0 and 3,100 in 1.1.1.
The single-directory check also matched 1.1.1. Offline dependency, lint
and formatting checks passed. Python passed 670 tests with one skip for
the installed documents extra. Synthetic cases covered changed or missing
files, unexpected files, a rewritten manifest, changed hashes, redirected
directories, malformed input and privacy of diagnostics.

These checks used the staged test releases. No clean Windows installation
was inspected in this phase. Verify installed bytes, desktop and uninstaller
signatures, public trust and timestamps separately. Live signing,
independent review and physical microphone recovery remain open.
See [ADR 030](../decisions/ADR-030.md).
