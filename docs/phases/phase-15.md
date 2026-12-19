# Phase 15 · Production release

**Implementation · 100% complete** for a test-signed per-user release on the reference machine. Clean install, upgrade, rollback and uninstall passed all 40 checks in a fresh, offline Windows Sandbox. The release and Phase 14 budgets were met on mains power. The operator agreed the release budgets on 19 Dec 2026.

JARVIS 1.0.0 is the first release. See the [deployment guide](../deployment.md) for installing, upgrading, rolling back and uninstalling.

## What a release contains

`scripts/build_release.py` stages these files and records each file's SHA-256 in `app\release.json`:

| Folder | Contents |
|---|---|
| `app\apps\backend` | Backend source tracked by Git, precompiled with unchecked-hash bytecode so each desktop question starts without compiling |
| `runtime\` | python.org embeddable Python 3.14.11 for x64, Lib\site-packages with the locked `backend` and `documents` extras, installed from uv.lock with hashes required and binary wheels only |
| Install root | `jarvis-desktop.exe`, signed before bundling, and `uninstall.exe`, signed by the bundler |

The installer is an NSIS per-user bundle from Tauri 2.13.1. It installs to `%LOCALAPPDATA%\JARVIS`, skips WebView2 installation, allows downgrades and downloads nothing. The installer, desktop executable and uninstaller are signed with SHA-256 Authenticode. The Python binaries keep the Python Software Foundation's signature.

### Installed layout

`core.config.resolve_home` and the Rust shell's `layout_for` apply the same rule. If `release.json` is beside the code, data lives in `%LOCALAPPDATA%\com.wilsoftlabs.jarvis`. Otherwise the checkout is used as before. A missing or relative `LOCALAPPDATA` fails closed. The Rust shell treats the stop as latched and the backend refuses to start. The desktop assistant runs `runtime\python.exe -E -s -B -m apps.backend.desktop` with the code folder as its working directory. The runtime's `python314._pth` fixes `sys.path` to the standard library, site-packages and `app\`.

### Versioned data and rollback

`apps/backend/version.py` holds the release version and data format. A test checks that pyproject.toml, Cargo.toml and package.json carry the same version.

| Step | Behavior |
|---|---|
| First start of an installed release | `release prepare` writes `data\format.json` with format 1 and the release version |
| Start of a different release | Copies `data\` to `backups\<UTC time>-<previous version>-f<format>`, then runs migrations from `release.MIGRATIONS`, then records the new release |
| Data from a newer format | Refused. The assistant shows **Data unavailable** and asks no questions |
| `release restore NAME` | Needs the shared stop latched, an interactive terminal and the word `RESTORE`. Saves the current data as another backup, then replaces it file by file |

Backups take SQLite files through the backup API and skip the stop flag, instance locks and journals. One prepare or restore runs at a time under an OS file lock. Each store still checks its own schema version, so a rolled-back CLI refuses a newer database even without the assistant. No migrations exist yet. Format 1 is the first release.

## Build

On the build machine: the [desktop prerequisites](phase-08.md), the Windows SDK signing tools, `npm.cmd ci --prefix apps/desktop`, and the approved embeddable Python zip in `.tools\python-embed`. The build script refuses a zip whose SHA-256 differs from the recorded value. The first bundle downloads NSIS and its Tauri plugins into `%LOCALAPPDATA%\tauri`.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\release_cert.ps1
uv run --locked python -B -m scripts.build_release
uv run --locked python -B -m scripts.build_release --version 1.0.1   # Upgrade test build only
uv run --locked python -B -m scripts.bench_release
```

`release_cert.ps1` creates `CN=Wilsoft Labs JARVIS Test Signing` once in the current user's store, with a 3072-bit RSA key that cannot be exported. It writes the public certificate to `build\release\jarvis-test-signing.cer`. A release build refuses uncommitted backend changes unless `--allow-dirty` is passed. Output is `build\release\<version>\` with the installer, `SHA256SUMS.txt` and a copy of the manifest. `--version` changes only the version recorded in the staged files and installer, so the upgrade and rollback checks have two releases to move between.

## Release benchmark

The operator chose this machine, a Core Ultra 5 115U with 15.6 GiB RAM and one display, as the reference hardware. The budgets below were proposed before measuring and agreed by the operator on 19 Dec 2026, after the mains-power runs. `scripts/bench_release.py` measures the built release image with a temporary per-user folder and fails on any missed or unmeasured budget.

On mains power, the 1.0.0 installer was rebuilt from commit `746de7f` and measured four times on 19 Dec 2026. Every run met every budget:

| Budget | Limit | Run 1 | Run 2 | Run 3 | Run 4 |
|---|---|---|---|---|---|
| Signed installer size | 40 MiB | 17 MiB | 17 MiB | 17 MiB | 17 MiB |
| Installed program files | 150 MiB | 57 MiB | 57 MiB | 57 MiB | 57 MiB |
| Integrity check, repeat runs | 3,000 ms | 1,539 ms | 2,031 ms | 1,719 ms | 1,509 ms |
| Desktop worker start p95 | 1,000 ms | 246 ms | 248 ms | 281 ms | 212 ms |
| Data backup, 10,000 memory records | 2,000 ms | 437 ms | 668 ms | 565 ms | 409 ms |
| Local Qwen answer p95, warm | 3,000 ms | 693 ms | 780 ms | 718 ms | 605 ms |
| Result | | Pass | Pass | Pass | Pass |

Run 1 followed the build directly. Its first integrity check took 10.8 s while antivirus scanned the new files. Later first checks took 1.6–2.3 s. The answer check sends a one-word prompt through the real installed worker and local Ollama, holding stdin open as the shell does.

Earlier the same day, on battery power with 3 GB of RAM free, the build from commit `a7cb3b3` was measured four times and passed only once:

| Budget | Limit | Run 1 | Run 2 | Run 3 | Run 4 |
|---|---|---|---|---|---|
| Signed installer size | 40 MiB | 17 MiB | 17 MiB | 17 MiB | 17 MiB |
| Installed program files | 150 MiB | 57 MiB | 57 MiB | 57 MiB | 57 MiB |
| Integrity check, repeat runs | 3,000 ms | 2,596 ms | Not reached | 2,086 ms | 2,147 ms |
| Desktop worker start p95 | 1,000 ms | **1,189 ms** | **Stalled** | 367 ms | 306 ms |
| Data backup, 10,000 memory records | 2,000 ms | 832 ms | Not reached | **2,113 ms** | 1,096 ms |
| Local Qwen answer p95, warm | 3,000 ms | 813 ms | Not reached | 777 ms | 732 ms |
| Result | | Fail | Fail | Fail | Pass |

On battery, run 1's first integrity check took 22.8 s. In run 2 one `import apps.backend.desktop` did not finish within 120 s, so the run stopped. The stall did not recur in five direct imports, two later battery runs or the four mains runs, and its cause is unknown.

The Phase 14 budgets and the Phase 11 memory evaluation were run again on the same machine as release evaluation benchmarks. See [Verification](#verification).

## Fresh-system acceptance

`scripts/release_sandbox.ps1` starts a fresh Windows Sandbox with networking, clipboard, audio and video off. It maps `build\release` read-only and a results folder writable. Inside the sandbox, `scripts/release_lifecycle.ps1` refuses to run anywhere but Windows Sandbox. It tries to trust the test certificate there only, records which stores accepted it, and then checks:

1. Installer signatures and checksums for both releases.
2. Silent clean install of 1.0.0: registration, Start menu shortcut, nothing under Program Files, signed executable and uninstaller, and `release verify`.
3. The desktop assistant opens and is ready, read through UI Automation, and prepares data format 1. The worker fails closed without Ollama. A memory record is saved through the installed CLI.
4. The installed shared stop: latched by the CLI, the assistant opens stopped, and a non-interactive clear is refused.
5. Upgrade to 1.0.1: program files verify with no leftovers, the assistant backs up 1.0.0 data, and the memory record is still there.
6. Rollback to 1.0.0: the same checks, with a backup of the 1.0.1 data.
7. Data from a newer format: `prepare` refuses it and the assistant shows **Data unavailable**.
8. Uninstall without the data choice removes program files, registration and shortcut and keeps data. A reinstall finds the memory record. Uninstall with `/DELETEAPPDATA` removes the data folder and JARVIS registry keys.

To run it, an administrator enables Windows Sandbox once and restarts:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM
```

Then, after building both releases:

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\release_sandbox.ps1
```

### Result on 19 Dec 2026

The 1.0.0 and 1.0.1 installers built from commit `746de7f` passed **40 of 40 checks** in Windows Sandbox, Windows 11 Enterprise 10.0.26100, with no network and WebView2 159.0.4402.72. Each install and verify matched all 1,377 program files. The upgrade backed up the 1.0.0 data and the rollback backed up the 1.0.1 data. The memory record survived upgrade, rollback, and an uninstall that kept data followed by a reinstall. Uninstalling with the data choice left no data folder, program files or JARVIS registry keys.

The sandbox's startup command runs without elevation. The certificate was added to the machine's trusted roots, but adding it to trusted publishers was refused. Windows reported every installer, executable and uninstaller signature as `Valid`. Without the trusted root, the script would accept only an intact hash signed by the release certificate's thumbprint. The first attempt stopped at the certificate import with access denied, before installing anything. The script now records each store and no longer stops on a refusal. The same 40 checks passed in two runs after that change.

## Verification

```powershell
uv lock --check
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --extra backend --extra browser --extra documents pytest -q -W error
cargo fmt --manifest-path apps/desktop/src-tauri/Cargo.toml --check
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked
npm.cmd run build --prefix apps/desktop
uv run --locked python -B -m scripts.bench_release
uv run --locked --extra backend python -B -m scripts.bench_budgets
uv run --locked --extra backend python -B -m scripts.eval_memory --semantic
```

On 19 December 2026:

- 411 tests passed and one platform test was skipped. New offline tests cover the layout rule, manifest damage and malformed manifests, first use, backups before a release change, migrations in order after the backup, refusal of newer data, concurrent prepares, restore with and without the stop, unknown and newer backups, and that output carries no data content. 6 Rust unit tests passed, including the installed and development layouts and the **Data unavailable** state.
- The 1.0.0 build staged 1,377 program files. The signed installer, executable and uninstaller carry the test certificate's thumbprint. The PSF signature on `python.exe` and `python314.dll` was unchanged by the bundler. `release verify` matched all 1,377 files in the bundled image.
- In the bundled runtime, the emergency, release, memory, tools, automation, API, chat and desktop modules import. Tkinter is absent.
- On mains power, the release benchmark passed all four runs of the rebuilt 1.0.0. On battery it had passed one of four. See [Release benchmark](#release-benchmark).
- On mains power, `scripts.bench_budgets` met all 10 Phase 14 budgets: shared stop 77 ms, observation to action 861 ms, audio 1,920 ms, reasoning 2,385 ms, peak working set 440 MiB, Ollama model 1,573 MiB, memory search 457 ms, automation tick 32 ms, toast 423 ms and idle runner CPU below timer resolution. Audio and reasoning are within 5 % of their budgets.
- On battery, `scripts.eval_memory --semantic` matched Phase 14: fused recall at rank one 0.93 overall and 0.83 for paraphrases, recall at rank three 1.00, and no out-of-scope results.
- `scripts.bench_budgets` met 8 of the 10 Phase 14 budgets and **failed two**. Memory search p95 was 1,072 ms against 500 ms, and the automation tick p95 was 137 ms against 100 ms. Phase 14 measured 463 ms and 77 ms on the same machine. The machine was on battery with 3 GB of RAM free, and every other measurement was also slower, for example local reasoning at 2,003 ms against 1,806 ms. Phase 15 did not change the search or tick code, only the default version recorded with new rows. Both passed on mains power, as above.

## Limitations

- **One fresh system.** The lifecycle ran in Windows Sandbox only, a Windows 11 Enterprise image with the host's build. Physical machines, Windows 10, SmartScreen and installs with Mark of the Web were not tested.
- **Test signature only.** The certificate is self-signed. Windows and SmartScreen do not trust it unless it is imported. Signatures carry no timestamp, so they stop validating when the certificate expires on 19 Dec 2027. The operator approved publishing the test-signed 1.0.0 on GitHub as a test release. The draft has the installer, checksum and public certificate, with a test-signed warning, and the operator publishes it. A supported public release still needs a trusted certificate and an RFC 3161 timestamp.
- **Upgrade pair.** 1.0.1 is 1.0.0 with another version number. No data migration has run in a real upgrade. Migrations are tested offline only.
- **Panels not packaged.** The control, agent, browser, voice and perception panels need Tkinter and stay in the development checkout. The browser extra is not bundled.
- **Integrity scope.** The manifest is not signed separately. `verify` detects damage and incomplete installs, not a local program that rewrites both files and manifest. The site-packages extension modules are not Authenticode-signed.
- **Unexplained import stall.** On battery, one worker import in the installed runtime stalled for over 120 s, and it has not recurred since. The desktop shell's 95-second turn deadline would report such a stall as a failed request. The cause is not known.
- **Battery power.** On battery, the release benchmark passed one of four runs and two Phase 14 budgets failed. The budgets hold on mains power only. Audio recognition and local reasoning are within 5 % of their budgets even then.
- **One machine.** Budgets apply to the reference machine. Other hardware can run `bench_release` and the Phase 14 scripts and add a profile.
- **Backups grow.** A backup is taken on every release change and never deleted automatically.
- **No automatic updates.** Upgrades and rollbacks are run by the user. Ollama and models are installed separately.

See [ADR 017](../decisions/ADR-017.md).
