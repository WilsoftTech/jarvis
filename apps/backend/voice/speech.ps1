# One bounded speech operation. Never persist microphone input or recognized text.
param([switch]$CommandStream)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Publish($message) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $message -Compress))
    [Console]::Out.Flush()
}

function New-EnglishVoice {
    $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    $voice.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet,
        [System.Speech.Synthesis.VoiceAge]::NotSet, 0, $culture)
    return $voice
}

try {
    Add-Type -AssemblyName System.Speech
    $request = if ($CommandStream) { @{mode='command'; input='fixture'} }
        else { [Console]::ReadLine() | ConvertFrom-Json }
    $culture = [Globalization.CultureInfo]::GetCultureInfo('en-US')
    $mode = $request.mode
    if ($mode -in 'speak','render') {
        if ($request.text -isnot [string] -or -not $request.text.Trim() -or $request.text.Length -gt 640) {
            throw 'Invalid speech'
        }
        $voice = New-EnglishVoice
        try {
            if ($mode -eq 'render') {
                $audio = [IO.MemoryStream]::new()
                $voice.SetOutputToWaveStream($audio)
            } else {
                $voice.SetOutputToDefaultAudioDevice()
            }
            Publish @{ready=$true}
            $voice.Speak($request.text)
            $voice.SetOutputToNull()
            if ($mode -eq 'render' -and $audio.Length -le 44) { throw 'Empty audio' }
            Publish @{done=$true}
        } finally {
            $voice.Dispose()
            if ($audio) { $audio.Dispose() }
        }
    } elseif ($mode -in 'wake','command','dictate','standby') {
        $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($culture)
        try {
            if ($mode -eq 'dictate') {
                $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
            } else {
                $options = if ($mode -eq 'standby') { 'Hey Jarvis' }
                    elseif ($mode -eq 'wake') { 'Jarvis','Hey Jarvis' }
                    else { 'hello','what time is it','what is the date','help','cancel' }
                $builder = [System.Speech.Recognition.GrammarBuilder]::new()
                $builder.Culture = $culture
                $builder.Append([System.Speech.Recognition.Choices]::new([string[]]$options))
                $wakeGrammar = [System.Speech.Recognition.Grammar]::new($builder)
                $engine.LoadGrammar($wakeGrammar)
                if ($mode -eq 'standby') {
                    # Give similar greetings a competing match instead of forcing them
                    # into the sole wake phrase. No competing match leaves this process.
                    $other = [System.Speech.Recognition.GrammarBuilder]::new('Hey')
                    $other.Culture = $culture
                    $other.AppendWildcard()
                    $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($other))
                    $names = [System.Speech.Recognition.GrammarBuilder]::new('Hey')
                    $names.Culture = $culture
                    $names.Append([System.Speech.Recognition.Choices]::new([string[]]@('Thomas','James','Travis','George')))
                    $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($names))
                }
            }
            # Pass low-confidence wake matches to Python, which applies WAKE_CONFIDENCE.
            if ($mode -in 'wake','standby') { $engine.UpdateRecognizerSetting('CFGConfidenceRejectionThreshold', 20) }
            # Continuous unmatched sound must not hold one standby read past its deadline.
            if ($mode -eq 'standby') { $engine.BabbleTimeout = [TimeSpan]::FromSeconds(4) }
            do {
                if ($CommandStream) {
                    $line = [Console]::ReadLine()
                    if ($null -eq $line) { break }
                    if ($line -cnotin $options) { throw 'Invalid fixture' }
                    $request.text = $line
                }
                if ($request.input -ceq 'fixture') {
                    if (-not $request.text) { throw 'Missing synthetic input' }
                    $audio = [IO.MemoryStream]::new()
                    if (-not $voice) { $voice = New-EnglishVoice }
                    $voice.SetOutputToWaveStream($audio)
                    $voice.Speak([string]$request.text)
                    $voice.SetOutputToNull()
                    $audio.Position = 0
                    $engine.SetInputToWaveStream($audio)
                } elseif ($request.input -ceq 'microphone') {
                    $engine.SetInputToDefaultAudioDevice()
                } else { throw 'Input not approved' }
                Publish @{ready=$true}
                do {
                    if ($request.meter -eq $true) {
                        $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(8)
                        Register-ObjectEvent -InputObject $engine -EventName RecognizeCompleted -SourceIdentifier TurnDone
                        try {
                            $engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Single)
                            do {
                                Publish @{level=[int]$engine.AudioLevel}
                                Start-Sleep -Milliseconds 100
                                $done = Get-Event -SourceIdentifier TurnDone -ErrorAction SilentlyContinue
                            } until ($done)
                            if ($done.SourceEventArgs.Error -or $done.SourceEventArgs.Cancelled) { throw 'Recognition stopped' }
                            $result = $done.SourceEventArgs.Result
                        } finally {
                            Unregister-Event -SourceIdentifier TurnDone
                            Remove-Event -SourceIdentifier TurnDone -ErrorAction SilentlyContinue
                        }
                    } else {
                        $result = $engine.Recognize([TimeSpan]::FromSeconds(8))
                    }
                    if ($mode -ne 'standby') { break }
                    # Only an exact match can leave the wake grammar. Never return rejected audio.
                    if ($result -and $result.Grammar -eq $wakeGrammar -and $result.Text -ieq 'Hey Jarvis' -and $result.Confidence -ge 0.30) { break }
                    $result = $null
                    if ($request.input -ceq 'fixture') { break }
                    Publish @{waiting=$true}
                } while ($true)
                $engine.SetInputToNull()
                if ($null -eq $result) {
                    Publish @{text=''; confidence=0}
                } else {
                    Publish @{text=$result.Text; confidence=[double]$result.Confidence}
                }
                if ($audio) { $audio.Dispose(); $audio = $null }
            } while ($CommandStream)
        } finally {
            $engine.Dispose()
            if ($voice) { $voice.Dispose() }
            if ($audio) { $audio.Dispose() }
        }
    } else { throw 'Unknown mode' }
} catch {
    exit 1
}
