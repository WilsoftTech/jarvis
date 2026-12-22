# Clean install, upgrade, rollback and uninstall of the signed JARVIS installers.
# Runs inside a fresh, offline Windows Sandbox started by scripts/release_sandbox.ps1.
# It changes the machine it runs on, so it refuses to run outside Windows Sandbox.
param(
    [Parameter(Mandatory)] [string]$Release,
    [Parameter(Mandatory)] [string]$Results,
    [string]$From = '1.0.0',
    [string]$To = '1.1.0',
    [switch]$KeepOpen,
    [switch]$ReviewCandidate
)
$ErrorActionPreference = 'Stop'
$checks = [System.Collections.Generic.List[object]]::new()
$artifacts = @{}
$install = Join-Path $env:LOCALAPPDATA 'JARVIS'
$home_ = Join-Path $env:LOCALAPPDATA 'com.wilsoftlabs.jarvis'
$data = Join-Path $home_ 'data'
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JARVIS'
$note = 'Lifecycle marker preference 4d1c'
$python = Join-Path $install 'runtime\python.exe'

function Add-Check([string]$Name, [bool]$Pass, [string]$Detail = '') {
    $checks.Add([pscustomobject]@{ name = $Name; pass = $Pass; detail = $Detail })
    $mark = if ($Pass) { 'PASS' } else { 'FAIL' }
    Write-Host "$mark  $Name  $Detail"
}

function Invoke-Jarvis([string[]]$Arguments, [string]$InputText = $null, [switch]$Fixture) {
    $info = [System.Diagnostics.ProcessStartInfo]::new($python)
    $prefix = @('-E', '-s', '-B')
    if (-not $Fixture) { $prefix += '-m' }
    $info.Arguments = ($prefix + $Arguments | ForEach-Object {
        if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -join ' '
    $info.WorkingDirectory = Join-Path $install 'app'
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    if ($InputText) {
        $bytes = [Text.Encoding]::UTF8.GetBytes($InputText + "`n")
        $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    }
    $process.StandardInput.Close()
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit(120000)) { $process.Kill(); throw 'JARVIS command timed out' }
    [pscustomobject]@{ code = $process.ExitCode; out = $stdout.Result.Trim(); err = $stderr.Result.Trim() }
}

# Signed by the release certificate with an intact hash. Without the machine-wide trust import,
# which needs elevation, the only accepted problem is that the root is not trusted.
function Test-Signature([string]$Path) {
    $sig = Get-AuthenticodeSignature -LiteralPath $Path
    $signer = $sig.SignerCertificate.Thumbprint -eq $script:thumbprint
    if ($sig.Status -eq 'Valid') { return @($signer, 'Valid') }
    $untrustedRoot = $sig.Status -eq 'UnknownError' -and $sig.StatusMessage -like '*root certificate which is not trusted*'
    @(($signer -and $untrustedRoot -and -not $script:trusted), "$($sig.Status), root not trusted")
}

function Install-Release([string]$Version) {
    $setup = Join-Path $Release "$Version\JARVIS_${Version}_x64-setup.exe"
    $p = Start-Process -FilePath $setup -ArgumentList '/S' -Wait -PassThru
    $shown = (Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue).DisplayVersion
    Add-Check "install $Version exits 0 and registers" ($p.ExitCode -eq 0 -and $shown -eq $Version) "exit $($p.ExitCode), registered $shown"
}

function Test-Integrity([string]$Version) {
    if ($To -in '1.1.3', '1.1.4' -and $ReviewCandidate) {
        $desktopHash = (Get-FileHash (Join-Path $install 'jarvis-desktop.exe')).Hash.ToLowerInvariant()
        $matchesBuild = $desktopHash -eq $pins.artifacts.$Version.installed_desktop
        Add-Check "desktop $Version matches the packaged executable" $matchesBuild
        if (-not $matchesBuild) { throw 'Desktop mismatch' }
        $artifacts[$Version].installed_desktop = $desktopHash
    }
    $installedHash = (Get-FileHash (Join-Path $install 'app\release.json')).Hash
    $expectedHash = (Get-FileHash (Join-Path $Release "$Version\release.json")).Hash
    Add-Check "installed manifest matches $Version build" ($installedHash -eq $expectedHash)
    $r = Invoke-Jarvis @('apps.backend.release', 'verify')
    Add-Check "program files of $Version match the manifest" ($r.code -eq 0 -and $r.out -like "JARVIS $Version*") ($r.out + $r.err)
    $exe = Test-Signature (Join-Path $install 'jarvis-desktop.exe')
    $un = Test-Signature (Join-Path $install 'uninstall.exe')
    Add-Check "installed executable and uninstaller of $Version are signed" ($exe[0] -and $un[0]) "$($exe[1]); $($un[1])"
}

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
function Get-PanelText([int]$ProcessId) {
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $ProcessId)
    $window = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $condition)
    if (-not $window) { return '' }
    $all = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
        [System.Windows.Automation.Condition]::TrueCondition)
    ($all | ForEach-Object { $_.Current.Name } | Where-Object { $_ }) -join ' | '
}

function Test-DraftAfterTalk([int]$ProcessId) {
    # Only in the fresh guest with audio input disabled. Target this window, never the foreground.
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $ProcessId)
    $window = [System.Windows.Automation.AutomationElement]::RootElement.FindFirst(
        [System.Windows.Automation.TreeScope]::Children, $condition)
    $scope = [System.Windows.Automation.TreeScope]::Descendants
    $all = $window.FindAll($scope, [System.Windows.Automation.Condition]::TrueCondition)
    $edit = $all | Where-Object { $_.Current.Name -eq 'Ask JARVIS' } | Select-Object -First 1
    $talk = $all | Where-Object { $_.Current.Name -match 'Talk$' } | Select-Object -First 1
    $review = $all | Where-Object { $_.Current.Name -like 'Review*' -and
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button } | Select-Object -First 1
    if (-not $edit -or -not $talk -or -not $review) { throw 'Draft controls unavailable' }
    $value = $edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    $draft = 'Keep this unsent test question'
    $value.SetValue($draft)
    Start-Sleep -Milliseconds 750
    if (-not $review.Current.IsEnabled -or $value.Current.Value -ne $draft) {
        throw 'Draft was not accepted by the editor'
    }
    $talk.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $deadline = (Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 400
        $text = Get-PanelText $ProcessId
        $notice = $text -match "Can't open the microphone|Microphone input stopped|No speech detected"
    } until ($notice -or (Get-Date) -gt $deadline)
    $preserved = $notice -and $review.Current.IsEnabled -and $value.Current.Value -eq $draft
    Add-Check 'unavailable microphone preserves the unsent draft' $preserved
}

function Start-Desktop([string]$Expect, [string]$Label, [switch]$CheckDraft) {
    $p = Start-Process -FilePath (Join-Path $install 'jarvis-desktop.exe') -PassThru
    $text = ''
    $deadline = (Get-Date).AddSeconds(45)
    while ((Get-Date) -lt $deadline -and $text -notlike "*$Expect*") {
        Start-Sleep -Milliseconds 500
        if ($p.HasExited) { break }
        $text = Get-PanelText $p.Id
    }
    Add-Check $Label ((-not $p.HasExited) -and $text -like "*$Expect*") "panel shows '$Expect': $($text -like "*$Expect*")"
    if ($Label -like "desktop $To opens*") {
        Add-Check 'Talk and Do available in the desktop' ($text -like '*Talk*' -and $text -match '\bDo\b')
    }
    try {
        if ($CheckDraft) {
            Start-Sleep -Seconds 3
            Test-DraftAfterTalk $p.Id
        }
    } finally {
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; $p.WaitForExit(10000) | Out-Null }
    }
}

function Test-Remembered([string]$When) {
    $r = Invoke-Jarvis @('apps.backend.memory', '--no-semantic', 'search', 'marker preference')
    Add-Check "memory record still present $When" ($r.code -eq 0 -and $r.out -like "*$note*") "exit $($r.code)"
}

function Wait-Gone([string]$Path, [int]$Seconds = 60) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Test-Path -LiteralPath $Path) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    -not (Test-Path -LiteralPath $Path)
}

function Invoke-Uninstall([string]$Arguments) {
    $p = Start-Process -FilePath (Join-Path $install 'uninstall.exe') -ArgumentList $Arguments -Wait -PassThru
    # The NSIS uninstaller copies itself to a temporary folder and returns at once.
    $gone = Wait-Gone (Join-Path $install 'jarvis-desktop.exe')
    $keyGone = $false
    $deadline = (Get-Date).AddSeconds(30)
    while (-not $keyGone -and (Get-Date) -lt $deadline) {
        $keyGone = -not (Test-Path $uninstallKey)
        if (-not $keyGone) { Start-Sleep -Milliseconds 500 }
    }
    [pscustomobject]@{ code = $p.ExitCode; filesGone = $gone; keyGone = $keyGone }
}

New-Item -ItemType Directory -Force $Results | Out-Null
Start-Transcript -Path (Join-Path $Results 'lifecycle.log') -Force | Out-Null
try {
    # Fresh, offline sandbox
    $isSandbox = $env:USERNAME -eq 'WDAGUtilityAccount'
    Add-Check 'running in a fresh Windows Sandbox' ($isSandbox -and -not (Test-Path $install) -and -not (Test-Path $home_)) "user $env:USERNAME"
    if (-not $isSandbox) { throw 'Refusing to change a machine that is not Windows Sandbox' }
    $os = Get-CimInstance Win32_OperatingSystem
    Add-Check 'Windows version recorded' $true "$($os.Caption) $($os.Version)"
    $offline = -not (Test-NetConnection -ComputerName 'www.python.org' -Port 443 -InformationLevel Quiet -WarningAction SilentlyContinue)
    Add-Check 'sandbox has no network' $offline
    $webview = Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}' -ErrorAction SilentlyContinue
    Add-Check 'WebView2 runtime present' ($null -ne $webview) "$($webview.pv)"

    # Trust the test certificate only inside this sandbox
    $cer = Join-Path $Release 'jarvis-test-signing.cer'
    $script:thumbprint = (New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 $cer).Thumbprint
    if ($ReviewCandidate -and $script:thumbprint -ne '08F21E118597DC285E7179944E442ED879476C1F') {
        throw 'Unexpected test certificate'
    }
    $imported = @{}
    foreach ($store in 'Root', 'TrustedPublisher') {
        try {
            Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\$store" -ErrorAction Stop | Out-Null
            $imported[$store] = 'imported'
        } catch {
            if ($_.Exception.HResult -ne -2147024891 -and $_.Exception -isnot [System.UnauthorizedAccessException]) { throw }
            $imported[$store] = 'access denied'  # Not elevated
        }
    }
    # Signatures can be Valid only when the root is trusted. Otherwise signer and hash are checked.
    $script:trusted = $imported['Root'] -eq 'imported'
    $mode = "machine Root: $($imported['Root']); TrustedPublisher: $($imported['TrustedPublisher'])"
    Add-Check 'signature check mode recorded' $true $mode
    if ($To -in '1.1.3', '1.1.4' -and $ReviewCandidate) {
        $pins = Get-Content -LiteralPath (Join-Path $Release "$To.json") -Raw | ConvertFrom-Json
    }
    foreach ($v in $From, $To) {
        $setup = Join-Path $Release "$v\JARVIS_${v}_x64-setup.exe"
        $sig = Test-Signature $setup
        $sum = (Get-Content (Join-Path $Release "$v\SHA256SUMS.txt")).Split(' ')[0]
        $hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
        $artifacts[$v] = @{
            installer = $hash
            manifest = (Get-FileHash (Join-Path $Release "$v\release.json")).Hash.ToLowerInvariant()
            signature = $sig[1]
        }
        if ($To -in '1.1.3', '1.1.4' -and $ReviewCandidate) {
            $artifacts[$v].desktop = (Get-FileHash (Join-Path $Release "$v\jarvis-desktop.exe")).Hash.ToLowerInvariant()
        }
        Add-Check "installer $v signed by the release certificate and checksum matches" ($sig[0] -and $sum -eq $hash) $sig[1]
        if (-not $sig[0] -or $sum -ne $hash) { throw 'Refusing an unverified installer' }
    }

    # The Sandbox account may be elevated. Positive dispatch runs on the isolated
    # standard-user desktop against the same manifest in release_sandbox.ps1.
    # Exercise the candidate first, with no program, data, registry or model from a prior run.
    Install-Release $To
    Test-Integrity $To
    Start-Desktop 'How can I help?' "desktop $To opens on a clean install"
    $r = Invoke-Jarvis @('apps.backend.voice.whisper', 'status')
    Add-Check 'no model bundled, Windows speech selected' ($r.code -eq 1 -and $r.err -like '*Windows speech selected*')
    $r = Invoke-Jarvis @('apps.backend.voice.whisper', 'import', 'C:\VoiceModel\ggml-small.en-q5_1.bin')
    Add-Check 'verified offline model import' ($r.code -eq 0)
    if ($To -eq '1.1.4' -and $ReviewCandidate) {
        Start-Desktop 'How can I help?' 'desktop reopens with the imported model' -CheckDraft
    }
    $probes = @('registry', 'voice', 'decline')
    if ([version]$To -ge [version]'1.1.1') { $probes += @('memory', 'geometry') }
    if ($To -in '1.1.2', '1.1.3', '1.1.4') { $probes += 'recovery' }
    if ($To -in '1.1.3', '1.1.4') { $probes += 'control_loss' }
    foreach ($probe in $probes) {
        $r = Invoke-Jarvis @('C:\Release\release_probe.py', $probe) -Fixture
        $detail = "exit $($r.code)"
        if ($r.code -ne 0) { $detail += ' ' + (($r.err -split '\r?\n' | Select-Object -Last 2) -join ' ') }
        Add-Check "installed $probe fixture" ($r.code -eq 0) $detail
    }
    Test-Integrity $To
    $u = Invoke-Uninstall '/S /DELETEAPPDATA'
    Add-Check 'clean candidate removed including model' ($u.filesGone -and $u.keyGone -and (Wait-Gone $home_ 30))

    # Clean install
    Install-Release $From
    Add-Check 'per-user install: nothing under Program Files' (-not (Test-Path "$env:ProgramFiles\JARVIS") -and -not (Test-Path "${env:ProgramFiles(x86)}\JARVIS"))
    $shortcut = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\JARVIS.lnk'
    Add-Check 'Start menu shortcut created' (Test-Path $shortcut)
    Test-Integrity $From
    Start-Desktop 'How can I help?' "desktop $From opens ready"
    $state = Get-Content (Join-Path $data 'format.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
    Add-Check 'first start prepared data format 1' ($state.format -eq 1 -and $state.version -eq $From) "$($state | ConvertTo-Json -Compress)"
    $r = Invoke-Jarvis @('apps.backend.desktop') 'Synthetic offline question'
    Add-Check 'desktop worker fails closed without Ollama' ($r.code -eq 1 -and -not $r.out)
    $r = Invoke-Jarvis @('apps.backend.memory', '--no-semantic', 'remember', $note)
    Add-Check 'memory record saved through the installed CLI' ($r.code -eq 0) "exit $($r.code)"

    # Shared stop in the installed layout, seen by the Rust shell
    $r = Invoke-Jarvis @('apps.backend.emergency', 'stop')
    Add-Check 'emergency stop latches in the per-user data folder' ($r.code -eq 0 -and (Test-Path (Join-Path $data 'emergency.stop')))
    Start-Desktop 'Emergency stop active' 'desktop starts stopped while latched'
    $r = Invoke-Jarvis @('apps.backend.emergency', 'clear')
    Add-Check 'clear refused without an interactive terminal' ($r.code -eq 6 -and (Test-Path (Join-Path $data 'emergency.stop')))
    Remove-Item -LiteralPath (Join-Path $data 'emergency.stop')  # The operator's interactive clear

    # Upgrade
    Install-Release $To
    Test-Integrity $To
    Start-Desktop 'How can I help?' "desktop $To opens ready after upgrade"
    $state = Get-Content (Join-Path $data 'format.json') -Raw | ConvertFrom-Json
    $backups = @(Get-ChildItem (Join-Path $home_ 'backups') -Directory -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
    Add-Check 'upgrade backed up data from the previous release' ($state.version -eq $To -and ($backups -like "*-$From-f1").Count -eq 1) ($backups -join ', ')
    Test-Remembered 'after upgrade'

    # 1.0.0 cannot know about the native voice libraries and workers introduced in 1.1.0.
    # Use the newer uninstaller's keep-data mode before reinstalling the previous program.
    $u = Invoke-Uninstall '/S'
    $left = @(Get-ChildItem $install -Recurse -File -ErrorAction SilentlyContinue).Count
    Add-Check 'rollback removes new program files and keeps memory' ($u.filesGone -and $u.keyGone -and $left -eq 0 -and (Test-Path (Join-Path $data 'memory.sqlite3'))) "$left files left"
    Install-Release $From
    Test-Integrity $From
    Start-Desktop 'How can I help?' "desktop $From opens ready after rollback"
    $state = Get-Content (Join-Path $data 'format.json') -Raw | ConvertFrom-Json
    $backups = @(Get-ChildItem (Join-Path $home_ 'backups') -Directory | Select-Object -ExpandProperty Name)
    Add-Check 'rollback backed up data from the newer release' ($state.version -eq $From -and ($backups -like "*-$To-f1").Count -eq 1) ($backups -join ', ')
    Test-Remembered 'after rollback'

    # A release refuses data written by a newer data format
    $formatFile = Join-Path $data 'format.json'
    $saved = Get-Content $formatFile -Raw
    Set-Content -LiteralPath $formatFile -Value '{"format": 99, "version": "9.9.9"}' -Encoding ascii
    $r = Invoke-Jarvis @('apps.backend.release', 'prepare')
    Add-Check 'prepare refuses data from a newer format' ($r.code -eq 1 -and $r.err -like '*newer JARVIS*')
    Start-Desktop 'Data unavailable' 'desktop stays unavailable on newer data'
    Set-Content -LiteralPath $formatFile -Value $saved -Encoding ascii -NoNewline

    # Uninstall, keeping data
    $u = Invoke-Uninstall '/S'
    Add-Check 'uninstall removes program files and registration' ($u.filesGone -and $u.keyGone -and -not (Test-Path $shortcut)) "files gone $($u.filesGone), key gone $($u.keyGone)"
    Add-Check 'uninstall keeps data by default' (Test-Path (Join-Path $data 'memory.sqlite3'))
    $left = @(Get-ChildItem $install -Recurse -File -ErrorAction SilentlyContinue).Count
    Add-Check 'no program files left behind' ($left -eq 0) "$left files"

    # Reinstall reuses the kept data, then uninstall with the data choice
    Install-Release $From
    Test-Remembered 'after reinstall'
    $u = Invoke-Uninstall '/S /DELETEAPPDATA'
    $dataGone = Wait-Gone $home_ 30
    Add-Check 'uninstall with the data choice removes program files and data' ($u.filesGone -and $u.keyGone -and $dataGone) "data gone $dataGone"
    Add-Check 'no JARVIS registry keys remain' (-not (Test-Path 'HKCU:\Software\Wilsoft Labs') -and -not (Test-Path $uninstallKey))
} catch {
    Add-Check 'lifecycle completed without an unexpected error' $false $_.Exception.Message
} finally {
    $failed = @($checks | Where-Object { -not $_.pass }).Count
    [pscustomobject]@{
        passed = $checks.Count - $failed; failed = $failed; checks = $checks
        from = $From; to = $To; signer = $script:thumbprint; artifacts = $artifacts
    } |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Results 'lifecycle.json') -Encoding utf8
    Stop-Transcript | Out-Null
    New-Item -ItemType File -Force (Join-Path $Results 'done') | Out-Null
    if (-not $KeepOpen) { Stop-Computer -Force }
}
