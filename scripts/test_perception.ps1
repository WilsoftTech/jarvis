# Opt-in integration check. Only the synthetic form created here can be selected.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class FixtureButton {
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern IntPtr CreateWindowEx(int ex, string type, string title, int style,
        int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);
}
'@
$worker = Join-Path $PSScriptRoot '..\apps\backend\perception\windows.ps1'

function Invoke-FixtureRead($action, $target) {
    $request = @{action=$action; picker=-1; expectedHandle=$form.Handle.ToInt64(); target=$target}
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
        $proc.StandardInput.WriteLine(($request | ConvertTo-Json -Compress))
        $proc.StandardInput.Close()
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while (-not $proc.HasExited) {
            [System.Windows.Forms.Application]::DoEvents()
            if (-not $form.Visible -or $timer.Elapsed.TotalSeconds -gt 10) {
                throw 'Fixture closed or timed out'
            }
            Start-Sleep -Milliseconds 15
        }
        if ($proc.ExitCode) { throw "Fixture $action unavailable or focus changed" }
        $output.Result | ConvertFrom-Json
    } finally {
        if (-not $proc.HasExited) { $proc.Kill() }
        $proc.Dispose()
    }
}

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
    $summary = Invoke-FixtureRead 'controls' $selected.target
    Write-Host "UI Automation: $($summary.controls.role) / Native: $($summary.controls.native)"
    if ($summary.controls.native -notcontains 'Button') { throw 'Missing accessible button' }
    if (($summary | ConvertTo-Json) -match 'Synthetic button') { throw 'Control text escaped' }
    Write-Host 'Control role verified without button text'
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
