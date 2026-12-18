param([switch]$Backend, [switch]$Browser)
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
    & $uv @options
    if ($LASTEXITCODE) { throw 'uv sync failed. Check uv.lock, Python 3.12-3.14 and package access.' }
    & $uv pip check
    if ($LASTEXITCODE) { throw 'Dependency check failed.' }
    if (-not (Test-Path -LiteralPath '.env')) {
        [System.IO.File]::Copy((Resolve-Path '.env.example').Path, (Join-Path $PWD '.env'))
    }
    Write-Host 'Foundation ready. Run .\.venv\Scripts\python.exe -m apps.backend.core'
    if ($Backend) { Write-Host 'Optional API ready. Run .\scripts\dev.ps1' }
    if ($Browser) { Write-Host 'Browser packages ready. Installed Microsoft Edge is required.' }
} finally {
    Pop-Location
}
