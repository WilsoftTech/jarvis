$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $python = '.\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Missing .venv. Run scripts\setup.ps1 -Backend first.'
    }
    & $python -c 'import fastapi, uvicorn, httpx'
    if ($LASTEXITCODE) { throw 'Run scripts\setup.ps1 -Backend to enable the optional API.' }
    & $python -m apps.backend.main
    if ($LASTEXITCODE) { throw 'Backend stopped with an error. Check setup, configuration and port availability.' }
} finally {
    Pop-Location
}
