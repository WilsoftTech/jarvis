param([switch]$BuildOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$before = $env:Path, $env:CARGO_HOME, $env:RUSTUP_HOME
Push-Location (Join-Path $root 'apps\desktop')
try {
    if (Test-Path "$root\.tools\cargo\bin\cargo.exe") {
        $env:CARGO_HOME = "$root\.tools\cargo"
        $env:RUSTUP_HOME = "$root\.tools\rustup"
        $env:Path = "$env:CARGO_HOME\bin;$env:Path"
    }
    foreach ($tool in 'cargo.exe', 'npm.cmd') {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            throw "Missing $tool. See docs/phases/phase-08.md."
        }
    }
    if (-not (Test-Path "$root\.venv\Scripts\python.exe")) {
        throw 'Run scripts/setup.ps1 -Backend before launching the assistant.'
    }
    & npm.cmd run build
    if ($LASTEXITCODE) { throw 'Frontend failed. Install locked packages as described in docs/phases/phase-08.md.' }
    & cargo.exe build --locked --manifest-path src-tauri/Cargo.toml
    if ($LASTEXITCODE) { throw 'Windows desktop compilation failed.' }
    if (-not $BuildOnly) {
        Start-Process -FilePath "$PWD\src-tauri\target\debug\jarvis-desktop.exe" -WorkingDirectory $root -WindowStyle Normal
    }
} finally {
    $env:Path, $env:CARGO_HOME, $env:RUSTUP_HOME = $before
    Pop-Location
}
