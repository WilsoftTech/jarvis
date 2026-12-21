# Phase 24 - Windows release candidate verification

**Implementation 100% complete** for local test packaging and the offline
candidate checks. Independent approval remains separate.

## Candidate

The revised 21 December 2026 test build uses the application sources at `a043c56`.
The builder's version override stages 1.1.1 without changing the repository's
1.1.0 version or data format 1. All 77 tracked backend files matched the
staged manifest after applying that override. The manifest lists 3,100 files.

- Local installer `build/release/1.1.1/JARVIS_1.1.1_x64-setup.exe`, 30,335,544 bytes.
- SHA-256 `f0d9a6dc719cd408a8db87ff51cb47bfa0c02e184fc28e1a05b322ea760b8c23`.
- Preserved rollback installer 1.1.0 with the original [Phase 20](phase-20.md) checksum.

This is a local test signature. No signing credentials, installer, model,
operator data or VM logs belong in Git.

## Battery performance

Windows reported battery operation at both ends of the Phase 14 workload.
No power settings changed. These are [sustained stream measurements](phase-23.md),
including generated speech and local Qwen. They do not measure battery life.

| Budget | Measured | Limit |
|---|---:|---:|
| Shared stop to quiet | 170.9 ms | 250 ms |
| Observation to action p95 | 141.4 ms | 1,000 ms |
| Concurrent audio p95 | 720.1 ms | 2,000 ms |
| Warm reasoning p95 | 1,085.6 ms | 2,500 ms |
| Peak process tree | 366.8 MiB | 512 MiB |
| Resident model | 1,573 MiB | 1,740.8 MiB |
| Memory search p95 | 302.2 ms | 500 ms |
| Automation tick p95 | 51.3 ms | 100 ms |
| Toast delivery | 696.1 ms | 2,000 ms |
| Idle runner CPU | 0.0% | 1% |

All ten limits held. The worst engine interrupt took 58.1 ms.

## Final package budgets

The release image matched the installer manifest. Windows reported battery
power at both ends of the run. All six release limits held.

| Budget | Measured | Limit |
|---|---:|---:|
| Signed installer | 29 MiB | 40 MiB |
| Installed program files | 117 MiB | 150 MiB |
| Slowest repeated integrity check | 2,219 ms | 3,000 ms |
| Worker startup p95 | 871 ms | 1,000 ms |
| Backup on upgrade with 10,000 memory records | 1,719 ms | 2,000 ms |
| Warm local Qwen reply through the packaged worker p95 | 1,409 ms | 3,000 ms |

The first full scan took 12,939 ms. The existing Phase 15 budget applies
to the slowest of the three subsequent scans.

## Integrity verification

The first test package at `55f927a` passed 62 Sandbox checks, but the
worst repeated verification times in two release runs were 4,123 and
4,398 ms against 3,000 ms. That superseded installer is retained separately
under `build/phase24-initial/1.1.1` with SHA-256
`0e0121ad21fa7923f12bef6baff766ed5601abddab1d05de84163ad268b1011c`.
An intermediate package at `c520213` still took 4,333 and 4,309 ms.
Its backup took 2,408 ms and 1,654 ms against a 2,000 ms limit. The final
verifier uses four readers, smaller reads and bounded groups of files
([ADR 026](../decisions/ADR-026.md)). Use the checksum to distinguish the
test packages, which share the same version.

## Reproduction

Use the [Phase 20 prerequisites](phase-20.md) with a retained 1.1.0 installer,
the local test certificate, the verified model and a clean application tree.
Use a fresh test version for a new build to avoid replacing earlier evidence.

```powershell
uv run --locked --no-sync python -B -m scripts.bench_budgets
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1
uv run --locked --no-sync python -B -m scripts.build_release --version 1.1.1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1 -From 1.1.0 -To 1.1.1
uv run --locked --no-sync python -B -m scripts.bench_release --version 1.1.1
```

The VM receives the release and model directories read-only. It writes only
to its own results directory on the host. Networking, microphone, camera and
clipboard redirection are disabled. A separate standard-user test verifies
launch and closure of a signed test dialog on a private desktop.

## Verification evidence

The local Python and desktop CI groups passed dependency, lint, formatting,
build and headless Edge checks. Python passed 596 tests with one skipped
because the document dependency was present. The desktop passed 14 tests.
Rust passed 20 with one opt-in integration test ignored.

The private standard-user desktop verified the positive signed dialog
operation. A fresh offline Windows Sandbox passed 62 of 62 checks. The VM
accepted the test root and denied the TrustedPublisher import. Windows
reported valid signatures for both installers, executables and uninstallers.
This verifies the local test chain only.

- The clean 1.1.1 installation matched all 3,100 files before and after the
  probes. It opened the desktop, imported the verified offline model,
  recognized generated speech and enforced empty-registry and decline behavior.
- New probes for candidates starting at 1.1.1 requested two independent
  geometry samples and verified a match in the last partial batch of 513
  in-memory vectors at the exact similarity threshold.
- The 1.1.0 to 1.1.1 upgrade and rollback each created backups and retained
  the synthetic record. The restored 1.1.0 desktop refused a newer data
  format. Default uninstall kept data, reinstall reused it and explicit
  removal cleared the profile and registration.

## Outstanding verification

The operator deferred physical microphone replacement. Independent review,
production signing and publication remain outside this verification run.
