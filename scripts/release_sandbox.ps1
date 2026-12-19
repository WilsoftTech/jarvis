# Runs scripts/release_lifecycle.ps1 in a fresh, offline Windows Sandbox and prints its results.
# Needs Windows Sandbox, which an administrator enables once with
#   Enable-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM
# followed by a restart. Build both installers first with scripts/build_release.py.
param([string]$From = '1.0.0', [string]$To = '1.0.1', [int]$TimeoutMinutes = 30, [switch]$KeepOpen)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$release = Join-Path $root 'build\release'
$results = Join-Path $release 'results'
$sandbox = Join-Path $env:SystemRoot 'System32\WindowsSandbox.exe'
if (-not (Test-Path $sandbox)) { throw 'Windows Sandbox is not enabled. See the note at the top of this script.' }
foreach ($v in $From, $To) {
    if (-not (Test-Path (Join-Path $release "$v\JARVIS_${v}_x64-setup.exe"))) {
        throw "Missing the $v installer. Run scripts/build_release.py first."
    }
}
if (-not (Test-Path (Join-Path $release 'jarvis-test-signing.cer'))) { throw 'Missing the public test certificate.' }
Copy-Item (Join-Path $PSScriptRoot 'release_lifecycle.ps1') $release -Force
Remove-Item -Recurse -Force $results -ErrorAction SilentlyContinue
New-Item -ItemType Directory $results | Out-Null
$keep = if ($KeepOpen) { ' -KeepOpen' } else { '' }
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
    <MappedFolder><HostFolder>$([System.Security.SecurityElement]::Escape($release))</HostFolder><SandboxFolder>C:\Release</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$([System.Security.SecurityElement]::Escape($results))</HostFolder><SandboxFolder>C:\Results</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>$([System.Security.SecurityElement]::Escape($command))</Command></LogonCommand>
</Configuration>
"@
$wsb = Join-Path $release 'jarvis-lifecycle.wsb'
Set-Content -LiteralPath $wsb -Value $config -Encoding utf8
Start-Process -FilePath $sandbox -ArgumentList "`"$wsb`""
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
while (-not (Test-Path (Join-Path $results 'done'))) {
    if ((Get-Date) -gt $deadline) { throw "No result after $TimeoutMinutes minutes. See $results." }
    Start-Sleep -Seconds 5
}
$report = Get-Content (Join-Path $results 'lifecycle.json') -Raw | ConvertFrom-Json
foreach ($c in $report.checks) { '{0}  {1}  {2}' -f $(if ($c.pass) { 'PASS' } else { 'FAIL' }), $c.name, $c.detail }
"$($report.passed) passed, $($report.failed) failed. Log: $(Join-Path $results 'lifecycle.log')"
if ($report.failed) { exit 1 }
