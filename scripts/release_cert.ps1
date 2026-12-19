# Creates the local test code-signing certificate for JARVIS release builds, once.
# The private key stays non-exportable in the current user's certificate store. The public
# certificate is written to build\release\jarvis-test-signing.cer so a test machine can
# trust it. Signatures from this certificate are trusted only where that file is imported.
$ErrorActionPreference = 'Stop'
$subject = 'CN=Wilsoft Labs JARVIS Test Signing'
$root = Split-Path -Parent $PSScriptRoot
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
    Where-Object { $_.Subject -eq $subject -and $_.NotAfter -gt (Get-Date).AddDays(30) } |
    Sort-Object NotAfter -Descending | Select-Object -First 1
if (-not $cert) {
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $subject `
        -CertStoreLocation Cert:\CurrentUser\My -KeyAlgorithm RSA -KeyLength 3072 `
        -HashAlgorithm SHA256 -KeyExportPolicy NonExportable -NotAfter (Get-Date).AddYears(1)
    Write-Host 'Created a new test signing certificate.'
}
$out = Join-Path $root 'build\release'
New-Item -ItemType Directory -Force $out | Out-Null
$file = Join-Path $out 'jarvis-test-signing.cer'
[System.IO.File]::WriteAllBytes($file, $cert.Export('Cert'))
Write-Host "Thumbprint $($cert.Thumbprint), valid until $($cert.NotAfter.ToString('yyyy-MM-dd'))."
Write-Host "Public certificate: $file"
