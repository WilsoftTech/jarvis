# Only for a disposable runner. Install no certificate, model or persistent service.
param([Parameter(Mandatory)][string]$Folder)
$ErrorActionPreference = 'Stop'
$hosted = $env:GITHUB_ACTIONS -eq 'true' -and $env:CI_RUNNER_KIND -eq 'github-hosted'
if (-not $hosted -and $env:USERNAME -ne 'WDAGUtilityAccount') {
    throw 'Installer smoke checks require a disposable Windows runner.'
}

$install = Join-Path $env:LOCALAPPDATA 'JARVIS'
$homePath = Join-Path $env:LOCALAPPDATA 'com.wilsoftlabs.jarvis'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JARVIS'
foreach ($item in $install, $homePath, $key) {
    if (Test-Path -LiteralPath $item) { throw 'Refusing to replace an existing installation or profile.' }
}
$setup = (Resolve-Path -LiteralPath (Join-Path $Folder 'unsigned-test-only.exe')).Path
$manifest = Join-Path $Folder 'release.json'
$version = (Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json).version
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid build version' }
$expected = (Get-FileHash -LiteralPath $manifest).Hash

function Invoke-SetupStep([string]$File) {
    $p = Start-Process -FilePath $File -ArgumentList '/S' -WindowStyle Hidden -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Installer operation failed with exit code $($p.ExitCode)" }
}

Invoke-SetupStep $setup
if ((Get-ItemProperty -LiteralPath $key).DisplayVersion -ne $version) { throw 'Wrong installed version' }
if (-not (Test-Path -LiteralPath (Join-Path $install 'jarvis-desktop.exe'))) { throw 'Desktop executable missing' }
if ((Get-FileHash -LiteralPath (Join-Path $install 'app\release.json')).Hash -ne $expected) {
    throw 'Installed manifest differs from the build'
}
$python = Join-Path $install 'runtime\python.exe'
& $python -B -m apps.backend.release verify
if ($LASTEXITCODE -ne 0) { throw 'Installed program files differ from the manifest' }
& $python -B -c 'import apps.backend.voice.pipe, apps.backend.hands.pipe, pywhispercpp.model, numpy'
if ($LASTEXITCODE -ne 0) { throw 'Installed worker imports failed' }
Invoke-SetupStep (Join-Path $install 'uninstall.exe')
$deadline = (Get-Date).AddSeconds(60)
while ((Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath (Join-Path $install 'jarvis-desktop.exe'))) {
    if ((Get-Date) -gt $deadline) { throw 'Uninstall did not complete' }
    Start-Sleep -Milliseconds 500
}
Write-Output "PASS  Unsigned $version installed, verified and uninstalled"
