# Run with a prepared local toolchain. The default never installs dependencies or JARVIS.
param([ValidateSet('All', 'Python', 'Desktop', 'Installer', 'Signing')][string]$Check = 'All')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

$before = $env:Path, $env:CARGO_HOME, $env:RUSTUP_HOME, $env:CARGO_TARGET_DIR
Push-Location $root
try {
    if (Test-Path -LiteralPath '.tools\cargo\bin\cargo.exe') {
        $env:CARGO_HOME = "$root\.tools\cargo"
        $env:RUSTUP_HOME = "$root\.tools\rustup"
        $env:Path = "$env:CARGO_HOME\bin;$env:Path"
    }
    $env:CARGO_TARGET_DIR = "$root\build\ci\target"
    $uv = 'uv.exe'
    if (Test-Path -LiteralPath '.tools\bin\uv.exe') { $uv = "$root\.tools\bin\uv.exe" }
    $run = @('run', '--offline', '--locked', '--no-sync')
    if ($Check -in 'All', 'Python') {
        Invoke-Checked $uv @('lock', '--check', '--offline')
        Invoke-Checked $uv @('sync', '--check', '--offline', '--locked', '--all-extras', '--inexact')
        Invoke-Checked $uv @('pip', 'check')
        Invoke-Checked $uv ($run + @('ruff', 'check', '.'))
        Invoke-Checked $uv ($run + @('ruff', 'format', '--check', '.'))
        $scratch = Join-Path $env:TEMP ("jarvis-ci-" + [guid]::NewGuid())
        Invoke-Checked $uv ($run + @('--extra', 'backend', 'python', '-B', '-m', 'pytest',
            '-q', '-rs', '--basetemp', $scratch))
    }
    if ($Check -in 'All', 'Desktop') {
        Push-Location apps/desktop
        try {
            Invoke-Checked npm.cmd @('test')
            Invoke-Checked npm.cmd @('run', 'build')
            Invoke-Checked cargo.exe @('test', '--offline', '--locked', '--manifest-path', 'src-tauri/Cargo.toml')
        } finally { Pop-Location }
        Invoke-Checked $uv ($run + @('python', '-B', '-m', 'scripts.check_view', '--out', 'build/ci/view'))
    }
    if ($Check -eq 'Installer') {
        Invoke-Checked $uv ($run + @('python', '-B', '-m', 'scripts.ci_installer'))
    }
    if ($Check -eq 'Signing') {
        Invoke-Checked $uv ($run + @('python', '-B', '-m', 'scripts.check_signing'))
    }
} finally {
    $env:Path, $env:CARGO_HOME, $env:RUSTUP_HOME, $env:CARGO_TARGET_DIR = $before
    Pop-Location
}
