# Phase 08 · Desktop application

**Implementation · 100% complete** for the Windows development build and local text interaction.

## Build and start

Use an interactive Windows session with WebView2, the Visual Studio C++ build tools and Windows SDK, an x64 MSVC Rust toolchain with Cargo, Node.js and npm. See the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/). The development machine used Rust 1.100.1, Node 26.15.1 and npm 11.21.3. The launcher detects a project-local Rust installation under `.tools/cargo` and `.tools/rustup` or uses Cargo on PATH.

Complete [Python setup](../../README.md) and ensure the existing digest-pinned Qwen3 model is available in local Ollama. No HTTP API server or token is required. On a fresh checkout use the following from the repository root. npm ci replaces the desktop dependency directory. The first build downloads dependencies from the lockfiles.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1 -Backend
npm.cmd ci --prefix apps/desktop --ignore-scripts --no-audit --no-fund
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\desktop.ps1
```

Use `-BuildOnly` to skip opening the assistant. For subsequent launches without rebuilding, run `.\apps\desktop\src-tauri\target\debug\jarvis-desktop.exe` in place. Exit from the tray before rebuilding. The executable depends on the checkout layout. Installer distribution belongs to Phase 15.

## Use

- Drag the header to move the floating panel. Enter one printable line of up to 1,024 UTF-8 bytes. Select **Review** and confirm the exact question within 30 seconds. **Deny** discards the proposal.
- **Approve once** sends the approved question to local inference. The provider deadline is 90 seconds. **Cancel request** releases the session and discards late answers.
- Esc, the close button and **Dismiss** clear the active turn and hide the window. Click the tray icon or use **Open JARVIS** to restore it.
- **Emergency stop** from the panel or tray cancels the turn and locks this assistant. Use **Exit JARVIS** from the tray and relaunch to resume. Only one instance per Windows user can hold the lock.
- Browser, perception and control remain separate utilities. [Phase 16](phase-16.md) adds voice turns to this panel. No automatic startup, overlays, global shortcuts or persistent chat history are added.

## Verification

After the frontend build, use the same Rust environment as the launcher. The final command opens an isolated test window and submits a synthetic question to local Ollama.

```powershell
if (Test-Path .\.tools\cargo\bin\cargo.exe) {
    $env:CARGO_HOME = "$PWD\.tools\cargo"
    $env:RUSTUP_HOME = "$PWD\.tools\rustup"
    $env:Path = "$env:CARGO_HOME\bin;$env:Path"
}
cargo fmt --manifest-path apps/desktop/src-tauri/Cargo.toml --check
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked -- --ignored --nocapture
```

Three Rust unit tests covered expiry, denial, stale decisions, validation and stop. The opt-in native test checked the instance lock and tray registration, dismissed and restored the real window, invoked the React controls for denial and approval, received a model answer and stopped a second active request. The tray exit handler returned code zero. Tray menu handlers were invoked directly. Physical taskbar clicks were not automated. Python tests separately verified private pipe validation and cancellation. See [ADR 010](../decisions/ADR-010.md).
