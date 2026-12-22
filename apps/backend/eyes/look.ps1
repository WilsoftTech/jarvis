# One in-memory capture of the window the operator is using. Never write image data to a file.
# JARVIS's own windows are skipped: every process above this one is excluded.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    Add-Type -AssemblyName System.Drawing
    Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class Eyes {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hwnd, out Rect bounds);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hwnd, IntPtr dc, uint flags);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr hwnd, int attr, out int value, int size);
    public static bool Cloaked(IntPtr hwnd) {
        int value;
        return DwmGetWindowAttribute(hwnd, 14, out value, 4) == 0 && value != 0;
    }
    // A capture that is almost entirely one dark colour means the window refused to render.
    public static bool Blank(System.Drawing.Bitmap image) {
        int dark = 0, total = 0;
        for (int y = 0; y < image.Height; y += Math.Max(1, image.Height / 24))
            for (int x = 0; x < image.Width; x += Math.Max(1, image.Width / 24)) {
                var c = image.GetPixel(x, y);
                total++;
                if (c.R < 8 && c.G < 8 && c.B < 8) dark++;
            }
        return total == 0 || dark * 100 >= total * 98;
    }
}
'@
    if ([Eyes]::SetThreadDpiAwarenessContext([IntPtr](-4)) -eq [IntPtr]::Zero) { throw 'DPI' }

    $request = [Console]::ReadLine() | ConvertFrom-Json
    if ($request.action -cne 'look') { throw 'Unsupported operation' }

    # This shell, the worker that started it and the JARVIS host above them.
    $excluded = @{}
    $current = $PID
    for ($depth = 0; $depth -lt 8 -and $current; $depth++) {
        $excluded[[uint32]$current] = $true
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $current"
        if (-not $process) { break }
        $current = $process.ParentProcessId
    }

    function Test-Candidate([IntPtr]$handle) {
        if ($handle -eq [IntPtr]::Zero -or [Eyes]::GetAncestor($handle, 2) -ne $handle) { return $false }
        if (-not [Eyes]::IsWindowVisible($handle) -or [Eyes]::IsIconic($handle) -or [Eyes]::Cloaked($handle)) { return $false }
        if ([Eyes]::GetWindowTextLength($handle) -le 0) { return $false }
        [uint32]$owner = 0
        if (-not [Eyes]::GetWindowThreadProcessId($handle, [ref]$owner) -or $excluded.ContainsKey($owner)) { return $false }
        $rect = New-Object 'Eyes+Rect'
        if (-not [Eyes]::GetWindowRect($handle, [ref]$rect)) { return $false }
        return ($rect.Right - $rect.Left) -ge 64 -and ($rect.Bottom - $rect.Top) -ge 64
    }

    # No foreground window means a secure desktop or the lock screen: never look past it.
    $handle = [Eyes]::GetForegroundWindow()
    if ($handle -eq [IntPtr]::Zero) { throw 'No foreground window' }
    $steps = 0
    while (-not (Test-Candidate $handle)) {
        $handle = [Eyes]::GetWindow($handle, 2)
        if ($handle -eq [IntPtr]::Zero -or ++$steps -gt 256) { throw 'No window to look at' }
    }

    $rect = New-Object 'Eyes+Rect'
    if (-not [Eyes]::GetWindowRect($handle, [ref]$rect)) { throw 'Window lost' }
    $width = $rect.Right - $rect.Left
    $height = $rect.Bottom - $rect.Top
    if ($width -gt 8192 -or $height -gt 8192 -or [long]$width * $height -gt 16777216) { throw 'Image too large' }
    $bitmap = [Drawing.Bitmap]::new($width, $height, [Drawing.Imaging.PixelFormat]::Format24bppRgb)
    try {
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        try {
            $dc = $graphics.GetHdc()
            try {
                # PW_RENDERFULLCONTENT also renders browser and modern app windows.
                if (-not [Eyes]::PrintWindow($handle, $dc, 2)) { throw 'Capture failed' }
            } finally { $graphics.ReleaseHdc($dc) }
        } finally { $graphics.Dispose() }
        if ([Eyes]::Blank($bitmap)) { throw 'Blank capture' }
        $scale = [Math]::Min(1.0, 1024.0 / [Math]::Max($width, $height))
        $small = [Drawing.Bitmap]::new($bitmap, [Math]::Max(1, [int]($width * $scale)), [Math]::Max(1, [int]($height * $scale)))
        try {
            $buffer = [IO.MemoryStream]::new()
            try {
                $small.Save($buffer, [Drawing.Imaging.ImageFormat]::Png)
                $image = [Convert]::ToBase64String($buffer.ToArray())
            } finally { $buffer.Dispose() }
        } finally { $small.Dispose() }
    } finally { $bitmap.Dispose() }
    [Console]::WriteLine((ConvertTo-Json -InputObject @{ image=$image } -Compress))
} catch {
    [Console]::WriteLine('{"error":true}')
    exit 1
}
