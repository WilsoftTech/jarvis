# One request from the local picker. Never write window text or image data to a file.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing, WindowsBase, UIAutomationClient, UIAutomationTypes
    Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WindowInfo {
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr GetWindowDpiAwarenessContext(IntPtr hwnd);
    public static Rect RenderBounds(IntPtr hwnd) {
        IntPtr old = SetThreadDpiAwarenessContext(GetWindowDpiAwarenessContext(hwnd));
        if (old == IntPtr.Zero) throw new InvalidOperationException();
        try {
            Rect bounds;
            if (!GetWindowRect(hwnd, out bounds)) throw new InvalidOperationException();
            return bounds;
        } finally {
            if (SetThreadDpiAwarenessContext(old) == IntPtr.Zero) throw new InvalidOperationException();
        }
    }
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hwnd, out Rect bounds);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    private static extern int GetClassName(IntPtr hwnd, System.Text.StringBuilder text, int size);
    public static string NativeType(IntPtr parent, IntPtr child) {
        if (child == IntPtr.Zero || !IsChild(parent, child)) return "";
        var name = new System.Text.StringBuilder(256);
        GetClassName(child, name, name.Capacity);
        switch (name.ToString().ToLowerInvariant()) {
            case "button": return "Button";
            case "edit": return "Edit";
            case "combobox": return "ComboBox";
            case "listbox": return "ListBox";
            case "static": return "Static";
            default: return "";
        }
    }
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hwnd, IntPtr dc, uint flags);

    // Count strong transitions along each proposed side without exporting pixels.
    public static int[] Edges(System.Drawing.Bitmap image, int x, int y, int w, int h) {
        var hits = new int[4];
        if (w < 12 || h < 12 || x < 2 || y < 2 ||
            x+w+2 > image.Width || y+h+2 > image.Height) return hits;
        for (int side=0; side<4; side++) {
            bool vertical = side < 2;
            for (int i=1; i<=7; i++) {
                int px = x + (vertical ? (side==0 ? 0 : w-1) : i*w/8);
                int py = y + (vertical ? i*h/8 : (side==2 ? 0 : h-1));
                int sign = side%2==0 ? 1 : -1;
                int dx = vertical ? sign : 0, dy = vertical ? 0 : sign;
                var outside = image.GetPixel(px-2*dx, py-2*dy);
                for (int d=0; d<=2; d++) {
                    var inside = image.GetPixel(px+d*dx, py+d*dy);
                    if (Math.Max(Math.Abs(inside.R-outside.R),
                        Math.Max(Math.Abs(inside.G-outside.G),Math.Abs(inside.B-outside.B))) >= 32) {
                        hits[side]++;
                        break;
                    }
                }
            }
        }
        return hits;
    }
}
'@
    if ([WindowInfo]::SetThreadDpiAwarenessContext([IntPtr](-4)) -eq [IntPtr]::Zero) { throw 'DPI' }

    function Get-DisplayLayout {
        foreach ($screen in [System.Windows.Forms.Screen]::AllScreens) {
            $b = $screen.Bounds
            [ordered]@{ x=$b.X; y=$b.Y; width=$b.Width; height=$b.Height; primary=$screen.Primary }
        }
    }

    function Get-ActiveTarget {
        $handle = [WindowInfo]::GetForegroundWindow()
        if ($request.expectedHandle -and $handle.ToInt64() -ne $request.expectedHandle) { throw 'Wrong selection' }
        if ($request.target -and $handle.ToInt64() -ne $request.target.handle) { throw 'Focus changed' }
        if ($handle -eq [IntPtr]::Zero -or -not [WindowInfo]::IsWindowVisible($handle) -or
            [WindowInfo]::IsIconic($handle)) { throw 'Window unavailable' }
        [uint32]$owner = 0
        $thread = [WindowInfo]::GetWindowThreadProcessId($handle, [ref]$owner)
        $rect = New-Object 'WindowInfo+Rect'
        if (-not $thread -or -not [WindowInfo]::GetWindowRect($handle, [ref]$rect)) { throw 'Window lost' }
        $process = Get-Process -Id $owner
        $w = $rect.Right - $rect.Left
        $h = $rect.Bottom - $rect.Top
        if ($w -le 0 -or $h -le 0) { throw 'Invalid bounds' }
        [ordered]@{
            handle=$handle.ToInt64(); owner=$owner; thread=$thread
            started=$process.StartTime.ToUniversalTime().Ticks.ToString()
            app=($process.ProcessName -replace '[^a-zA-Z0-9_. -]', '?')
            x=$rect.Left; y=$rect.Top; width=$w; height=$h
        }
    }

    function Assert-ActiveTarget {
        $now = Get-ActiveTarget
        foreach ($key in $now.Keys) {
            if ([string]$now[$key] -cne [string]$request.target.$key) { throw 'Target changed' }
        }
        if ($now.owner -eq $request.picker) { throw 'Picker selected' }
    }

    function Get-ControlSummary {
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
        $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
        $queue = New-Object System.Collections.Queue
        $queue.Enqueue($root)
        $seen = 0
        while ($queue.Count -gt 0 -and $seen -lt 128) {
            $parent = $queue.Dequeue()
            $child = $walker.GetFirstChild($parent)
            while ($null -ne $child -and $seen -lt 128) {
                $seen++
                $info = $child.Current
                if ($info.ProcessId -eq $target.owner -and -not $info.IsPassword) {
                    $queue.Enqueue($child)
                    $box = $info.BoundingRectangle
                    if (-not $info.IsOffscreen -and -not $box.IsEmpty -and
                        $box.Width -gt 0 -and $box.Height -gt 0 -and
                        $box.Left -ge $target.x -and $box.Top -ge $target.y -and
                        $box.Right -le ($target.x + $target.width) -and
                        $box.Bottom -le ($target.y + $target.height)) {
                        $item = [ordered]@{ role=$info.ControlType.ProgrammaticName; enabled=$info.IsEnabled
                            native=[WindowInfo]::NativeType($handle,[IntPtr]$info.NativeWindowHandle)
                            x=[int]$box.Left; y=[int]$box.Top; width=[int]$box.Width; height=[int]$box.Height }
                        if ($request.guide -and $item.native) { $item.child = $info.NativeWindowHandle }
                        $item
                    }
                }
                $child = $walker.GetNextSibling($child)
            }
        }
        if ($request.action -eq 'visual' -and $seen -ge 128) { throw 'Incomplete tree' }
    }

    function Get-WindowObservation {
        if ($target.width -gt 8192 -or $target.height -gt 8192 -or
            [long]$target.width * $target.height -gt 16777216) { throw 'Image too large' }
        $bitmap = [Drawing.Bitmap]::new($target.width, $target.height, [Drawing.Imaging.PixelFormat]::Format24bppRgb)
        try {
            $graphics = [Drawing.Graphics]::FromImage($bitmap)
            try {
                Assert-ActiveTarget
                $dc = $graphics.GetHdc()
                try {
                    if (-not [WindowInfo]::PrintWindow($handle, $dc, 0)) { throw 'Capture failed' }
                } finally { $graphics.ReleaseHdc($dc) }
            } finally { $graphics.Dispose() }
            Assert-ActiveTarget
            if ($request.action -eq 'visual') {
                $bounds = [WindowInfo]::RenderBounds($handle)
                $sx = ($bounds.Right-$bounds.Left) / $target.width
                $sy = ($bounds.Bottom-$bounds.Top) / $target.height
                foreach ($item in $controls) {
                    $hits = [WindowInfo]::Edges($bitmap, [int](($item.x-$target.x)*$sx),
                        [int](($item.y-$target.y)*$sy), [int]($item.width*$sx), [int]($item.height*$sy))
                    ,$hits
                }
                return
            }
            $scale = [Math]::Min(1.0, [Math]::Min(720.0 / $bitmap.Width, 400.0 / $bitmap.Height))
            $preview = [Drawing.Bitmap]::new($bitmap, [Math]::Max(1,[int]($bitmap.Width*$scale)), [Math]::Max(1,[int]($bitmap.Height*$scale)))
            try {
                $buffer = [IO.MemoryStream]::new()
                try {
                    $preview.Save($buffer, [Drawing.Imaging.ImageFormat]::Png)
                    [Convert]::ToBase64String($buffer.ToArray())
                } finally { $buffer.Dispose() }
            } finally { $preview.Dispose() }
        } finally { $bitmap.Dispose() }
    }

    $request = [Console]::ReadLine() | ConvertFrom-Json
    if ($request.action -in 'preview','controls','visual','overlay' -and (-not $request.target -or -not $request.picker)) {
        throw 'Missing selection'
    }
    switch -CaseSensitive ($request.action) {
        'displays' { $result = @{ displays=@(Get-DisplayLayout) } }
        'select' {
            $target = Get-ActiveTarget
            if ($target.owner -eq $request.picker) { throw 'Picker selected' }
            $result = @{ target=$target; displays=@(Get-DisplayLayout) }
        }
        'controls' {
            Assert-ActiveTarget
            $target = $request.target
            $handle = [IntPtr]([long]$target.handle)
            $result = @{ controls=@(Get-ControlSummary) }
            Assert-ActiveTarget
        }
        'preview' {
            Assert-ActiveTarget
            $target = $request.target
            $handle = [IntPtr]([long]$target.handle)
            $result = @{ preview=Get-WindowObservation }
            Assert-ActiveTarget
        }
        'visual' {
            Assert-ActiveTarget
            $target = $request.target
            $handle = [IntPtr]([long]$target.handle)
            $controls = @(Get-ControlSummary)
            $edges = @(Get-WindowObservation)
            Assert-ActiveTarget
            $after = @(Get-ControlSummary)
            if ((ConvertTo-Json -InputObject $controls -Compress) -cne
                (ConvertTo-Json -InputObject $after -Compress)) { throw 'Layout changed' }
            $result = @{ visual=$controls; edges=$edges }
            Assert-ActiveTarget
        }
        'overlay' {
            Assert-ActiveTarget
            Add-Type -Path (Join-Path $PSScriptRoot 'Guide.cs') -ReferencedAssemblies System.Drawing,System.Windows.Forms
            $handle = [IntPtr]([long]$request.target.handle)
            if ($request.steps.Count -lt 1 -or $request.steps.Count -gt 4) { throw 'Invalid guide' }
            $guide = [JarvisGuide]::new($handle, $request.target.owner)
            try {
                foreach ($step in $request.steps) {
                    $child = [IntPtr]([long]$step.child)
                    if ([WindowInfo]::NativeType($handle,$child) -cne $step.native) { throw 'Changed role' }
                    $guide.Add($child,$step.native,$step.x,$step.y,$step.width,$step.height)
                }
                Assert-ActiveTarget
                $guide.RunGuide()
                $result = @{ ended=$true }
            } finally { $guide.Dispose() }
        }
        default { throw 'Unsupported operation' }
    }
    [Console]::WriteLine((ConvertTo-Json -InputObject $result -Depth 5 -Compress))
} catch {
    [Console]::WriteLine('{"error":true}')
    exit 1
}
