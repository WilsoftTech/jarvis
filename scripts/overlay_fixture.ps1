# Sourced by test_perception.ps1 only for the synthetic guide test.
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
public static class OverlayProbe {
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr p,IntPtr prev,string cls,string title);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h,int index);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point pt);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h,IntPtr dc,uint flags);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,int msg,int wp,int lp);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    public static IntPtr Find(uint pid) {
        IntPtr hwnd=IntPtr.Zero;
        uint id;
        while((hwnd=FindWindowEx(IntPtr.Zero,hwnd,null,"JARVIS visual guide"))!=IntPtr.Zero) {
            GetWindowThreadProcessId(hwnd,out id);
            if(id==pid && IsWindowVisible(hwnd)) return hwnd;
        }
        return IntPtr.Zero;
    }
    public static bool Aligned(IntPtr overlay,IntPtr child,int[] frame,int[] box) {
        int flags=0x080800a0;
        if ((GetWindowLong(overlay,-20)&flags)!=flags) throw new Exception("Missing pointer safety flags");
        int x=box[0]+box[2]/2, y=box[1];
        var old=SetThreadDpiAwarenessContext(new IntPtr(-4));
        try {
            using(var bitmap=new Bitmap(frame[2],frame[3])) {
                using(var graphics=Graphics.FromImage(bitmap)) {
                    var dc=graphics.GetHdc();
                    try { if(!PrintWindow(overlay,dc,0)) return false; }
                    finally { graphics.ReleaseHdc(dc); }
                }
                if(bitmap.GetPixel(x-frame[0],y-frame[1]).ToArgb()!=Color.FromArgb(91,231,255).ToArgb())
                    return false;
            }
            if(WindowFromPoint(new Point(x,y))!=child) throw new Exception("Highlight intercepted pointer");
            return true;
        } finally { SetThreadDpiAwarenessContext(old); }
    }
}
'@

function Test-GuideStep($processId, $index) {
    if ($index -ge 3) { return $index }
    $overlay = [OverlayProbe]::Find($processId)
    if ($overlay -eq [IntPtr]::Zero) { return $index }
    $child = if ($index -eq 2) { $edit } else { $button }
    if (-not [OverlayProbe]::Aligned($overlay,$child,[FixtureButton]::Physical($overlay),[FixtureButton]::Physical($child))) {
        return $index
    }
    Write-Host "Guide check $index aligned, non-activating and click-through"
    if ($index -eq 0) {
        if (-not [FixtureButton]::MoveWindow($button,40,42,180,36,$true)) { throw 'Resize failed' }
    } elseif (-not [OverlayProbe]::PostMessage($overlay,0x312,(3-$index),0)) {
        throw 'Synthetic guide shortcut failed'
    }
    return ($index+1)
}

$edit = [FixtureButton]::CreateWindowEx(0, 'EDIT', '', 0x50800000,
    20, 115, 188, 34, $form.Handle, [IntPtr]::Zero, [IntPtr]::Zero, [IntPtr]::Zero)
[System.Windows.Forms.Application]::DoEvents()
$scan = Invoke-FixtureRead 'visual' $selected.target
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $steps = $scan | ConvertTo-Json -Depth 5 -Compress | .\.venv\Scripts\python.exe -B -c @'
import json,sys
from apps.backend.perception.visual import guide_steps
scan=json.load(sys.stdin)
print(json.dumps(guide_steps(scan['visual'],scan['edges'])))
'@ | ConvertFrom-Json
    if ($steps.Count -ne 2) { throw 'Expected two unique guide controls' }
    $result = Invoke-FixtureRead 'overlay' $selected.target $steps
    if (-not $result.ended) { throw 'Guide did not end' }
    Write-Host 'Guide advance and dismissal verified'
} finally { Pop-Location }
