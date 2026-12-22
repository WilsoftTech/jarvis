# Runs scripts/release_lifecycle.ps1 in a fresh, offline Windows Sandbox and prints its results.
# Needs Windows Sandbox, which an administrator enables once with
#   Enable-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM
# followed by a restart. Build both installers first with scripts/build_release.py.
param([string]$From = '1.0.0', [string]$To = '1.1.0', [int]$TimeoutMinutes = 30, [switch]$KeepOpen, [switch]$ReviewCandidate)
$ErrorActionPreference = 'Stop'
if ($From -notmatch '^[0-9]+\.[0-9]+\.[0-9]+\z' -or $To -notmatch '^[0-9]+\.[0-9]+\.[0-9]+\z' -or $From -eq $To) {
    throw 'Use two distinct numeric release versions.'
}
$root = Split-Path -Parent $PSScriptRoot
$release = Join-Path $root 'build\release'
$results = Join-Path $release ("results-" + [guid]::NewGuid())
$modelDir = Join-Path $root 'models\whisper'
if (-not (Test-Path (Join-Path $modelDir 'ggml-small.en-q5_1.bin'))) { throw 'Prepare the Phase 19 model first.' }
$sandbox = Join-Path $env:SystemRoot 'System32\WindowsSandbox.exe'
if (-not (Test-Path $sandbox)) { throw 'Windows Sandbox is not enabled. See the note at the top of this script.' }
foreach ($v in $From, $To) {
    if (-not (Test-Path (Join-Path $release "$v\JARVIS_${v}_x64-setup.exe"))) {
        throw "Missing the $v installer. Run scripts/build_release.py first."
    }
}
if (-not (Test-Path (Join-Path $release 'jarvis-test-signing.cer'))) { throw 'Missing the public test certificate.' }
# Require real launch and close on a standard-user desktop. The VM separately tests
# refusal through installed workers, and must verify against this exact same manifest.
$stage = Join-Path $release "stage\$To"
$manifest = (Get-FileHash (Join-Path $release "$To\release.json")).Hash
if ($ReviewCandidate) {
    if ("$From/$To" -notin '1.1.0/1.1.1', '1.1.1/1.1.2', '1.1.2/1.1.3', '1.1.3/1.1.4') { throw 'Unknown review pair.' }
    if ($To -in '1.1.3', '1.1.4') {
        & (Join-Path $root '.venv\Scripts\python.exe') -I -B (Join-Path $PSScriptRoot 'check_payload.py') --candidate $To --staged
    } else {
        & (Join-Path $root '.venv\Scripts\python.exe') -B (Join-Path $PSScriptRoot 'review_release.py') --candidate $To --preflight
    }
    if ($LASTEXITCODE -ne 0) { throw 'Candidate preflight failed.' }
}
if ((Get-FileHash (Join-Path $stage 'app\release.json')).Hash -ne $manifest) {
    throw 'Staged release does not match the installer manifest.'
}
& (Join-Path $stage 'runtime\python.exe') -B (Join-Path $PSScriptRoot 'check_release_control.py')
if ($LASTEXITCODE -ne 0) { throw 'Isolated standard-user application control failed.' }
Copy-Item (Join-Path $PSScriptRoot 'release_lifecycle.ps1') $release -Force
if ($To -in '1.1.3', '1.1.4' -and $ReviewCandidate) {
    Copy-Item (Join-Path $root "docs\releases\$To.json") $release -Force
}
foreach ($fixture in 'test_hands.py', 'release_probe.py') {
    Copy-Item (Join-Path $PSScriptRoot $fixture) $release -Force
}
New-Item -ItemType Directory $results | Out-Null
$keep = if ($KeepOpen) { ' -KeepOpen' } else { '' }
if ($ReviewCandidate) { $keep += ' -ReviewCandidate' }
$command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Release\release_lifecycle.ps1 -Release C:\Release -Results C:\Results -From $From -To $To$keep"
$config = @"
<Configuration>
  <Networking>Disable</Networking>
  <vGPU>Disable</vGPU>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <PrinterRedirection>Disable</PrinterRedirection>
  <MappedFolders>
    <MappedFolder><HostFolder>$([System.Security.SecurityElement]::Escape($modelDir))</HostFolder><SandboxFolder>C:\VoiceModel</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$([System.Security.SecurityElement]::Escape($release))</HostFolder><SandboxFolder>C:\Release</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$([System.Security.SecurityElement]::Escape($results))</HostFolder><SandboxFolder>C:\Results</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>$([System.Security.SecurityElement]::Escape($command))</Command></LogonCommand>
</Configuration>
"@
$wsb = Join-Path $release 'jarvis-lifecycle.wsb'
Set-Content -LiteralPath $wsb -Value $config -Encoding utf8
Start-Process -WindowStyle Hidden -FilePath $sandbox -ArgumentList "`"$wsb`""
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
while (-not (Test-Path (Join-Path $results 'done'))) {
    if ((Get-Date) -gt $deadline) { throw "No result after $TimeoutMinutes minutes. See $results." }
    Start-Sleep -Seconds 5
}
$report = Get-Content (Join-Path $results 'lifecycle.json') -Raw | ConvertFrom-Json
foreach ($c in $report.checks) { '{0}  {1}  {2}' -f $(if ($c.pass) { 'PASS' } else { 'FAIL' }), $c.name, $c.detail }
"$($report.passed) passed, $($report.failed) failed. Log: $(Join-Path $results 'lifecycle.log')"
if ($report.failed) { exit 1 }
if ($ReviewCandidate) {
    & (Join-Path $root '.venv\Scripts\python.exe') -B (Join-Path $PSScriptRoot 'review_release.py') --candidate $To --results $results
    if ($LASTEXITCODE -ne 0) { throw 'Candidate evidence failed verification.' }
}
