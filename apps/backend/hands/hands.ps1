# One task's native host. Reads one JSON request per line and answers with one JSON line.
# Never writes window text, typed text or element names anywhere but the parent's pipe.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
try {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing, UIAutomationClient, UIAutomationTypes, WindowsBase
    Add-Type -Path (Join-Path $PSScriptRoot 'Hands.cs') -ReferencedAssemblies System.Windows.Forms, System.Drawing, UIAutomationClient, UIAutomationTypes, WindowsBase
    # Per-monitor aware, so automation bounds and the outline use physical pixels.
    [void][JarvisHands]::SetProcessDpiAwarenessContext([IntPtr](-4))
} catch {
    [Console]::WriteLine('{"error":"start"}')
    exit 1
}
[Console]::WriteLine('{"ready":true}')
[Console]::Out.Flush()

while ($null -ne ($line = [Console]::ReadLine())) {
    try {
        $r = $line | ConvertFrom-Json
        $result = switch -CaseSensitive ($r.op) {
            'windows' { @{ windows = @([JarvisHands]::Windows()) } }
            'process' { @{ process = [JarvisHands]::Process([uint32]$r.pid) } }
            'elements' { @{ elements = @([JarvisHands]::Elements([long]$r.hwnd, [long]$r.pid, [long]$r.content)) } }
            'invoke' { @{ done = [JarvisHands]::Invoke([long]$r.hwnd, [string]$r.runtime) } }
            'toggle' { @{ done = [JarvisHands]::Toggle([long]$r.hwnd, [string]$r.runtime) } }
            'name' { @{ name = [JarvisHands]::Name([long]$r.hwnd, [string]$r.runtime) } }
            'send' { @{ value = [JarvisHands]::Send([long]$r.hwnd, [uint32]$r.msg, [long]$r.w, [long]$r.l) } }
            'post' { @{ done = [JarvisHands]::Post([long]$r.hwnd, [uint32]$r.msg, [long]$r.w) } }
            'focus' { @{ done = [JarvisHands]::Focus([long]$r.hwnd) } }
            'exists' { @{ done = [JarvisHands]::Exists([long]$r.hwnd) } }
            'signer' {
                $s = Get-AuthenticodeSignature -LiteralPath ([string]$r.path)
                @{ status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject }
            }
            'package' {
                $p = Get-AppxPackage -Name ([string]$r.name) | Select-Object -First 1
                if ($p) { @{ family = $p.PackageFamilyName; location = $p.InstallLocation; kind = [string]$p.SignatureKind } }
                else { @{ family = '' } }
            }
            'mark' { [JarvisHands]::Show([long]$r.hwnd, [int]$r.left, [int]$r.top, [int]$r.right, [int]$r.bottom, [string]$r.label); @{ done = $true } }
            'unmark' { [JarvisHands]::Hide(); @{ done = $true } }
            default { throw 'op' }
        }
        [Console]::WriteLine((ConvertTo-Json -InputObject $result -Depth 6 -Compress))
    } catch {
        [Console]::WriteLine('{"error":"failed"}')
    }
    [Console]::Out.Flush()
}
[JarvisHands]::Hide()
