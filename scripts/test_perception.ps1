# Opt-in integration check. Only the synthetic form created here can be selected.
param([switch]$DpiAware, [switch]$Guide)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class FixtureButton {
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd, [Out] int[] rect);
    public static int[] Physical(IntPtr hwnd) {
        var old = SetThreadDpiAwarenessContext(new IntPtr(-4));
        if (old == IntPtr.Zero) throw new InvalidOperationException();
        try {
            int[] rect = new int[4];
            if (!GetWindowRect(hwnd, rect)) throw new InvalidOperationException();
            return new int[]{ rect[0], rect[1], rect[2]-rect[0], rect[3]-rect[1] };
        } finally { SetThreadDpiAwarenessContext(old); }
    }
    [DllImport("user32.dll")]
    public static extern bool MoveWindow(IntPtr hwnd, int x, int y, int w, int h, bool repaint);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern IntPtr CreateWindowEx(int ex, string type, string title, int style,
        int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);
}
'@
$worker = Join-Path $PSScriptRoot '..\apps\backend\perception\windows.ps1'

function Invoke-FixtureRead($action, $target, $steps) {
    $request = @{action=$action; picker=-1; expectedHandle=$form.Handle.ToInt64(); target=$target}
    if ($Guide) { $request.guide=$true; $request.steps=@($steps | ForEach-Object { $_ }) }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path $PSHOME 'powershell.exe'
    $start.Arguments = '-NoProfile -NonInteractive -MTA -ExecutionPolicy RemoteSigned -File "' + $worker + '"'
    $start.CreateNoWindow = $true
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.EnvironmentVariables.Remove('JARVIS_API_TOKEN')
    $proc = [Diagnostics.Process]::Start($start)
    try {
        $output = $proc.StandardOutput.ReadToEndAsync()
        $proc.StandardInput.WriteLine(($request | ConvertTo-Json -Compress -Depth 5))
        $proc.StandardInput.Close()
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $stage = 0
        while (-not $proc.HasExited) {
            [System.Windows.Forms.Application]::DoEvents()
            if ($action -eq 'overlay') {
                $stage = Test-GuideStep $proc.Id $stage
            }
            if (-not $form.Visible -or $timer.Elapsed.TotalSeconds -gt 10) {
                throw 'Fixture closed or timed out'
            }
            Start-Sleep -Milliseconds 15
        }
        if ($proc.ExitCode) { throw "Fixture $action unavailable or focus changed" }
        if ($action -eq 'overlay' -and $stage -ne 3) { throw 'Guide ended early' }
        $output.Result | ConvertFrom-Json
    } finally {
        if (-not $proc.HasExited) { $proc.Kill() }
        $proc.Dispose()
    }
}

if ($DpiAware) { $null = [FixtureButton]::SetThreadDpiAwarenessContext([IntPtr](-4)) }
$form = [System.Windows.Forms.Form]::new()
try {
    $form.Text = 'JARVIS test only - closes automatically'
    $form.StartPosition = 'CenterScreen'
    $form.ClientSize = [Drawing.Size]::new(380,180)
    $form.BackColor = [Drawing.Color]::SeaGreen
    $form.Show()
    $button = [FixtureButton]::CreateWindowEx(0, 'BUTTON', 'Synthetic button', 0x50000000,
        20, 20, 130, 30, $form.Handle, [IntPtr]::Zero, [IntPtr]::Zero, [IntPtr]::Zero)
    if ($button -eq [IntPtr]::Zero) { throw 'Button creation failed' }
    $form.Activate()
    [System.Windows.Forms.Application]::DoEvents()
    $selected = Invoke-FixtureRead 'select' $null
    if ($selected.target.handle -ne $form.Handle.ToInt64() -or $selected.target.owner -ne $PID) {
        throw 'Unexpected fixture identity'
    }
    Write-Host "Synthetic foreground identified on layout with $($selected.displays.Count) display(s)"
    if ($Guide) {
        . (Join-Path $PSScriptRoot 'overlay_fixture.ps1')
        return
    }
    $summary = Invoke-FixtureRead 'controls' $selected.target
    Write-Host "UI Automation: $($summary.controls.role) / Native: $($summary.controls.native)"
    if ($summary.controls.native -notcontains 'Button') { throw 'Missing accessible button' }
    if (($summary | ConvertTo-Json) -match 'Synthetic button') { throw 'Control text escaped' }
    Write-Host 'Control role verified without button text'
    Push-Location (Join-Path $PSScriptRoot '..')
    try {
        foreach ($scale in 1.0,1.25,1.5,2.0) {
            $width = [int](128*$scale)
            $height = [int](32*$scale)
            if (-not [FixtureButton]::MoveWindow($button,20,20,$width,$height,$true)) {
                throw 'Fixture resize failed'
            }
            [System.Windows.Forms.Application]::DoEvents()
            $expected = [FixtureButton]::Physical($button)
            $scan = Invoke-FixtureRead 'visual' $selected.target
            if ($scan.preview -or ($scan | ConvertTo-Json -Depth 5) -match 'Synthetic button') {
                throw 'Unexpected visual payload'
            }
            $scan | ConvertTo-Json -Depth 5 -Compress | .\.venv\Scripts\python.exe -B -c @'
import json, sys
from apps.backend.perception.visual import locate
scan = json.load(sys.stdin)
found = locate(scan['visual'],scan['edges'])
if len(found)!=1 or found[0].role!='Button':
    raise SystemExit('Unexpected fixture location')
box = found[0]
if (box.x,box.y,box.width,box.height)!=tuple(map(int,sys.argv[1:])):
    raise SystemExit('Incorrect physical bounds')
print('Physical pixels',box.width,box.height)
'@ @expected
            if ($LASTEXITCODE) { throw 'Visual location failed' }
            Write-Host "Button verified at fixture scale $scale"
        }
        $null = [FixtureButton]::MoveWindow($button,20,20,130,30,$true)
        $other = [FixtureButton]::CreateWindowEx(0, 'BUTTON', 'Second', 0x50000000,
            20, 110, 130, 30, $form.Handle, [IntPtr]::Zero, [IntPtr]::Zero, [IntPtr]::Zero)
        if ($other -eq [IntPtr]::Zero) { throw 'Second button creation failed' }
        [System.Windows.Forms.Application]::DoEvents()
        $duplicate = Invoke-FixtureRead 'visual' $selected.target
        $duplicate | ConvertTo-Json -Depth 5 -Compress | .\.venv\Scripts\python.exe -B -c @'
import json, sys
from apps.backend.perception.visual import locate
scan = json.load(sys.stdin)
if len(scan['visual'])!=2 or locate(scan['visual'],scan['edges']):
    raise SystemExit('Ambiguous fixture should have no match')
'@
        if ($LASTEXITCODE) { throw 'Ambiguity check failed' }
        Write-Host 'Ambiguous pair refused'
    } finally { Pop-Location }
    $stale = $selected.target.PSObject.Copy()
    $stale.width += 1
    $rejected = $false
    try { $null = Invoke-FixtureRead 'preview' $stale }
    catch {
        if ($_.Exception.Message -ne 'Fixture preview unavailable or focus changed') { throw }
        $rejected = $true
    }
    if (-not $rejected) { throw 'Stale bounds unexpectedly accepted' }
    Write-Host 'Stale geometry refused'
    $result = Invoke-FixtureRead 'preview' $selected.target
    $bytes = [IO.MemoryStream]::new([Convert]::FromBase64String($result.preview))
    try {
        $image = [Drawing.Bitmap]::new($bytes)
        try {
            $pixel = $image.GetPixel([int]($image.Width/2),[int]($image.Height/2))
            if ($pixel.ToArgb() -ne [Drawing.Color]::SeaGreen.ToArgb()) { throw 'Unexpected preview' }
            Write-Host 'In-memory synthetic color verified'
        } finally { $image.Dispose() }
    } finally { $bytes.Dispose() }
} finally { $form.Dispose() }
