param([switch]$Backend, [switch]$Browser, [switch]$Voice)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $uv = '.\.tools\bin\uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) {
        $uv = (Get-Command uv.exe -ErrorAction Stop).Source
    }
    $options = @('sync', '--locked', '--inexact', '--no-build')
    if ($Backend) { $options += @('--extra', 'backend') }
    if ($Browser) { $options += @('--extra', 'browser') }
    if ($Voice) { $options += @('--extra', 'voice') }
    & $uv @options
    if ($LASTEXITCODE) { throw 'uv sync failed. Check uv.lock, Python 3.12-3.14 and package access.' }
    & $uv pip check
    if ($LASTEXITCODE) { throw 'Dependency check failed.' }
    if ($Voice) {
        # Downloads the pinned Whisper model (190 MB) once and keeps it only if its SHA-256 matches.
        & '.\.venv\Scripts\python.exe' -B -m apps.backend.voice.whisper fetch
        if ($LASTEXITCODE) { throw 'Whisper model download failed. Rerun to retry; nothing partial is kept.' }
    }
    if (-not (Test-Path -LiteralPath '.env')) {
        [System.IO.File]::Copy((Resolve-Path '.env.example').Path, (Join-Path $PWD '.env'))
    }
    Write-Host 'Foundation ready. Run .\.venv\Scripts\python.exe -m apps.backend.core'
    if ($Backend) { Write-Host 'Optional API ready. Run .\scripts\dev.ps1' }
    if ($Browser) { Write-Host 'Browser packages ready. Installed Microsoft Edge is required.' }
    if ($Voice) { Write-Host 'Local Whisper dictation ready for the desktop assistant.' }
} finally {
    Pop-Location
}
