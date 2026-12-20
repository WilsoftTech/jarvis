# Phase 20 - Windows release integration

**Implementation 100% complete** for JARVIS 1.1.0, a test-signed Windows x64 installer.

## Scope

Package the Phase 18 desktop, Phase 16 voice worker, Phase 17 approved application
control and Phase 19 Whisper runtime. Reuse the locked voice extra. There are no
new dependency versions. The operator chooses when to import or fetch the model.
See [installed setup](../deployment.md#installed-voice-and-application-control) and
[ADR 022](../decisions/ADR-022.md). Data format 1 and the existing emergency stop,
registration and single-use approval requirements are unchanged.

## Reproduce the acceptance run

Use the local signing and build prerequisites from [Phase 15](phase-15.md). Keep the
original 1.0.0 installer, checksum and test certificate under the release output folder.
Use the verified Phase 19 model in the checkout. Run from a clean checkout with all
development extras installed and the repository tools on PATH.

~~~powershell
uv lock --check
uv pip check
uv run --locked --no-sync ruff check .
uv run --locked --no-sync ruff format --check .
uv run --locked --extra backend --no-sync python -B -m pytest -q
Push-Location apps/desktop
npm test
npm run build
cargo test --locked --manifest-path src-tauri/Cargo.toml
Pop-Location
uv run --locked --no-sync python -B -m scripts.check_view --out build/view
uv run --locked --no-sync python -B -m scripts.build_release
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/release_sandbox.ps1
~~~

The VM runs offline with microphone, camera and clipboard disabled. The release and
model folders are mapped read-only. Each run writes a new results folder. Only the
disposable VM installs the test certificate and programs. The script checks the
candidate on a clean profile, then tests upgrade from 1.0.0, rollback, data protection
and both uninstall choices. Keep the prior signed installer for recovery.

## Application control checks

The Windows Sandbox image used for this release lacks classic Notepad. The native
host also reports the guest process as elevated or inaccessible. Keep that check in
place. A signed dialog did not become an eligible target when started inside the VM.

The runner requires two independent checks. It runs the staged interpreter on a new
private desktop under a standard Windows account, verifies its files and requires
the approved launch and confirmed closure of a signed Windows dialog. The existing
desktop stays untouched. Inside the VM it requires a byte-identical release manifest
and verifies installed files against that manifest. It tests empty-registry denial and
a declined launch with no second review through the installed worker. Neither a refusal
nor an unavailable dialog counts as successful dispatch in the positive test.

## Local evidence on 20 December 2026

- Installer JARVIS_1.1.0_x64-setup.exe, 30,314,504 bytes. SHA-256
  dbe34a3755faf59f05c3737c0e2a57ed27a7b74abb4d0e3e6fecba22fbe2e499.
- Release sources at b46eac0. The first packaging attempt changed five hard-linked
  DLLs when Tauri signed them. The original wheel files in the development environment
  and cache were restored and verified against RECORD. A separate runtime build with
  private copies and pre-signing matched the final candidate manifest for every
  runtime file produced. All tracked backend files matched too.
- Lock, dependency, Ruff lint and format checks passed. Python tests had 548 passes
  and one skip for the absent-extra case because documents was installed. Desktop
  tests had 14 passes. Cargo had 16 passes and one opt-in native test ignored.
  The desktop build and headless Edge view checks passed. A staged desktop worker
  answered a synthetic arithmetic question using the local Ollama service.
- The standard-user test confirmed launch and close. The VM used the same program
  manifest and verified all 3,098 files before and after the installed worker checks.
  The guest trusted the test root for signature verification. TrustedPublisher import
  was denied. No trust settings on the host were changed.

The final offline Windows Sandbox lifecycle passed **60 of 60 checks**. This includes
clean installation, upgrade from 1.0.0, keep-data rollback with zero leftover program
files, memory retention, newer-format refusal and both uninstall choices. The
standard-user positive control test is separate from those 60 checks.

## Verification boundaries

A real embedded Whisper model decodes synthetic speech in memory. A fixed test plan
and fixture approvals isolate application control from inference. The production
worker still requires registration and a separate approval for each step. View tests
use a stub host. These checks do not establish live microphone accuracy, Qwen plan
quality, performance on battery, public signing or independent approval.
