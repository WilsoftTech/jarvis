# Phase 21 - Windows continuous integration

**Implementation 100% complete** for the Windows workflow and local checks. The hosted workflow passed on 23 December 2026. See [Hosted runs](#hosted-runs).

## What runs

[Windows CI](../../.github/workflows/windows.yml) defines one check named **Windows verification**.
It runs on pushes, pull requests, merge groups and manual dispatch. Each job has a
60-minute limit. A newer run cancels an older run on the same pull request.

The workflow uses Windows Server 2025 x64, Python 3.14, uv 0.13.17, Node 26 and
stable Rust. Actions are pinned by commit. Existing Python, npm and Cargo lockfiles
remain authoritative. A failed command stops verification. The final step checks for
tracked changes, including lockfile drift. See [ADR 023](../decisions/ADR-023.md).

## Reproduce locally

Use a clean development checkout with the Windows toolchain from [Phase 08](phase-08.md),
Microsoft Edge and uv on PATH. To prepare missing dependencies, run the following in
PowerShell. These setup commands can download packages. npm ci replaces node_modules.
Use the same Cargo home for fetch and verification. If the checkout has local Rust
tools, use the project environment described in Phase 08.

~~~powershell
uv sync --locked --all-extras --no-build --python 3.14
npm.cmd ci --prefix apps/desktop --ignore-scripts --no-audit --no-fund
cargo fetch --locked --target x86_64-pc-windows-msvc --manifest-path apps/desktop/src-tauri/Cargo.toml
~~~

With dependencies present, run the checks from the repository root.

~~~powershell
powershell.exe -NoProfile -File scripts/ci.ps1
~~~

Use -Check Python or -Check Desktop to repeat one group. The Python group checks
the lock, installed packages, Ruff lint and formatting, then runs pytest including
the security audit and release tests. The desktop group runs npm tests and the
TypeScript build before locked Rust tests and headless Edge. The tests use fixtures.
No microphone, app registration, Ollama service, model or private settings are required.

## Disposable installer check

After the desktop build, -Check Installer builds a debug NSIS fixture in build/ci/smoke.
It needs the [Phase 15](phase-15.md) Python archive and Tauri bundling tools.
On CI the archive comes from python.org and the shared release builder checks its
SHA-256 before extraction. Native wheels, tracked backend code, compilation, import
checks and manifest generation use the existing release routines. No signing key is used.

The hosted runner executes scripts/smoke_installer.ps1 only with an empty installation
and profile. It checks the registered version, executable, manifest equality, installed
file hashes and worker imports, then runs the silent uninstaller and checks removal.
Never distribute this unsigned fixture. Continue to run the [Phase 20](phase-20.md)
signed lifecycle separately before releasing. No installer or screenshot is uploaded.

## Verification evidence

On 20 December 2026, actionlint 1.7.12 accepted the workflow. The four action references
were checked against public tags. A clean local environment resolved the locked Python
wheels and npm packages from cache. A Windows-specific Cargo fetch passed. Python had
553 passes and one expected skip because the documents extra was present. The desktop
had 14 test passes and a successful build. Rust had 16 passes and one ignored opt-in
Ollama integration test. Headless Edge had zero failures. A fresh offline Windows
Sandbox installed the unsigned 1.1.0 fixture, verified all 3,098 files, imported the
voice and application workers with their native dependencies and uninstalled it.

The tests also check failure propagation, refusal on a local or populated profile,
resource selection, pinned action references and read-only workflow permissions.

## Hosted runs

The first six hosted runs, from 21 to 23 December 2026, passed the Python group and
failed the desktop group, so the installer steps never ran. The job log was not
available. Running the view check locally without a GPU failed two checks that always
expected the real-time core. The view keeps a still core on software renderers by design.

The check now reads the renderer itself. It requires the real-time core on hardware and
the still core otherwise, and prints a note when the real-time core is not exercised.
Every machine also checks the software renderer. Startup checks wait for the text
instead of a fixed delay, which failed locally under load. Hosted runners do not cover
the real-time core, so run the desktop group on a PC with a GPU before release.

The [seventh run](https://github.com/WilsoftTech/jarvis/actions/runs/51365160104) passed
every step on commit 7782a3f in about seven minutes. It was the first hosted run to
build the unsigned installer, install it, verify the files and worker imports, and
uninstall it. The final check found no tracked changes.

## Activation

Repository rules can now require
**Windows verification** before merging. This implementation does not change those
settings, grant release permissions or constitute independent approval.
