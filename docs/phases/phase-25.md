# Phase 25 - Windows release review

**Implementation 100% complete** for local evidence checks and the reviewer
handoff. Independent approval is pending.

## Candidate under review

Use the [candidate record](../releases/1.1.1.json) from a trusted checkout.
It identifies the final 1.1.1 test installer built from application commit
`a043c56555802dc3899b019476ff2d999f75d732` and the 1.1.0 rollback package.
Earlier installers reused the candidate version. The matching SHA-256 is
`f0d9a6dc719cd408a8db87ff51cb47bfa0c02e184fc28e1a05b322ea760b8c23`.
The [Phase 24 report](phase-24.md) covers the battery and release budgets.
The [decision record](../decisions/ADR-027.md) describes how evidence is matched.

## Reproduce locally

Use the prepared Windows checkout from Phase 24. Preserve the two installer
directories, their manifests and checksum files, the staged candidate, the
public test certificate and the verified local Whisper model. These files
are outside Git. Rebuilding can produce a different digest.

1. Compare both installers and manifests, the checksum files and certificate
   to the tracked record. This step reads files only.

   ```powershell
   .venv\Scripts\python.exe -B -m scripts.review_release --preflight
   ```

2. With authorization for the private test desktop and disposable VM, run
   the lifecycle from the repository root. The host opens and closes a
   signed test dialog on the private desktop. Only the offline VM imports
   the certificate and installs the programs. Audio input stays disabled.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1 -From 1.1.0 -To 1.1.1 -ReviewCandidate
   ```

3. The runner checks the completed report automatically. To repeat only
   the comparison, supply the directory containing the reported lifecycle
   log. Do not substitute the latest folder by timestamp.

   ```powershell
   .venv\Scripts\python.exe -B -m scripts.review_release --results build/release/results-d13918f0-996c-4213-b672-e197425f9792
   ```

An exit code of 1 blocks the review summary. Check the artifact identities,
the completion marker, both signature statuses and every named check. A
historical report without the artifact hashes requires a fresh run. Keep
guest transcripts and machine paths out of the review record.

## Local verification on 21 December 2026

The [sanitized summary](../releases/1.1.1.review.json) records 62 successful
checks from a fresh offline VM. The private desktop test also passed. Windows
reported valid signatures for both installers after the VM imported the test
root. The VM denied the separate TrustedPublisher import. The raw local
`lifecycle.json` has SHA-256
`1f3e34de4bff1b75f0ef6475ccacb98c29849f108980da1a475cb019666a8d87`.
The earlier Phase 24 report was correctly refused because it lacked hashes.

`scripts/ci.ps1` passed dependency checks, Ruff, the desktop build and headless
Edge. Python passed 620 tests with one dependency-absence test skipped.
Desktop passed 14 and Rust passed 20 with one optional native test ignored.
No installer was rebuilt, re-signed or published.

## Independent reviewer checklist

- Establish the expected commit, certificate and hashes independently.
  Confirm both packages came from the intended source and review the
  changes since the previous release, especially the verifier and worker
  shutdown paths.
- Reproduce the checks above. Inspect clean startup, model import, denial
  behavior, emergency stop, backup, rollback, data retention and deletion.
  Confirm the 62 checks include the repeated integrity checks at each step.
- Evaluate the battery results and the initial integrity scan separately
  from repeat timings. Physical microphone replacement is still deferred.
- Record reviewer, date, full installer SHA-256, findings, unresolved risks
  and disposition in a separate review. A new installer requires
  a new comparison. The automated summary never approves distribution.

Production signing and authorization to publish remain separate decisions.
