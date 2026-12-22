# Deploying JARVIS on Windows

This guide is for the person installing, upgrading, rolling back or removing JARVIS on a Windows PC. See the [Phase 20 release checks](phases/phase-20.md) and [original build prerequisites](phases/phase-15.md).

## Check program files without launching JARVIS

Before running a restored or newly installed copy, use a trusted checkout
and an independently recorded version and manifest digest. Follow the
[Phase 28 instructions](phases/phase-28.md). If the check fails, keep the
copy stopped, confirm the expected release and investigate the mismatch.
Keep the original evidence and use a verified rollback package if needed.

## Release signing

After preparing the unsigned CI build, run the [Phase 27 packaging check](phases/phase-27.md)
before using an updated Tauri or NSIS toolchain. Investigate changes to the
expected files before authorizing any key use.

The [Phase 26 offline check](phases/phase-26.md) requires the Windows SDK
signing tools and produces no installer. Test builds remain under
`build/release/`. Reserve `build/production/` for separately authorized
builds with a reviewed source version, signer and timestamp service.
Preserve partial outputs for inspection after failure. Use a fresh workspace
for retries. Never import the development certificate to validate public trust.

## What gets installed

| Part | Location | Replaced on upgrade and rollback | Removed on uninstall |
|---|---|---|---|
| Desktop assistant, uninstaller | `%LOCALAPPDATA%\JARVIS` | Yes | Yes |
| Backend code (`app\`) and Python 3.14 runtime (`runtime\`) | `%LOCALAPPDATA%\JARVIS` | Yes | Yes |
| Start menu shortcut and uninstall entry | Your user profile and `HKCU` | Yes | Yes |
| Optional Whisper model | `%LOCALAPPDATA%\com.wilsoftlabs.jarvis\models\whisper` | No | Only if you choose |
| Memory, jobs, app registrations, connectors, `.env`, emergency stop, backups | `%LOCALAPPDATA%\com.wilsoftlabs.jarvis` | No | Only if you choose |

The installer is per user. It needs no administrator rights and writes nothing under Program Files or `HKLM`. It never downloads anything.

## Getting a release

For local review of the specific 1.1.1 test candidate, follow the
[independent review checklist](phases/phase-25.md). Several local test builds
share that version. Check the full installer digest before selecting a build.

The [1.1.1 verification build](phases/phase-24.md) is a local test candidate. Keep the original 1.1.0 installer and checksum for rollback. The candidate has no public release or production signing approval.

Releases are published on the [GitHub releases page](https://github.com/WilsoftTech/jarvis/releases) after the operator reviews them. Each release has the installer, `SHA256SUMS.txt` and the public test certificate `jarvis-test-signing.cer`. Current releases are **test releases**: signed with a test certificate that Windows does not trust, and meant for test machines only.

Before running a downloaded installer, check that the signer is the JARVIS test certificate recorded in this repository:

```powershell
(Get-AuthenticodeSignature .\JARVIS_1.1.0_x64-setup.exe).SignerCertificate.Thumbprint
# Expect 08F21E118597DC285E7179944E442ED879476C1F
```

The status will read `UnknownError`, meaning the root is not trusted, unless the certificate is imported as below. `HashMismatch` or `NotSigned` means the file was changed: do not run it.

## Before installing

- Windows 11, 64-bit, with the Microsoft Edge WebView2 runtime, which Windows 11 includes. The installer does not fetch it. Windows 10 has not been tested.
- For answers, [Ollama](https://ollama.com) serving the pinned `qwen3-vl:2b-instruct` model on loopback. Memory search by meaning also needs `qwen3-embedding:0.6b`. Install models separately. The assistant opens without them and reports that local inference is unavailable.
- Check the installer against `SHA256SUMS.txt` from the same release folder:

```powershell
Get-FileHash .\JARVIS_1.1.0_x64-setup.exe -Algorithm SHA256
```

### Trusting a test-signed release

Current releases are signed with the local test certificate `CN=Wilsoft Labs JARVIS Test Signing`, not a certificate Windows trusts by default. Without trust, Windows reports an unknown publisher and SmartScreen may warn. Only on a test machine you control, import `jarvis-test-signing.cer` from an elevated PowerShell:

```powershell
Import-Certificate -FilePath .\jarvis-test-signing.cer -CertStoreLocation Cert:\LocalMachine\Root
Import-Certificate -FilePath .\jarvis-test-signing.cer -CertStoreLocation Cert:\LocalMachine\TrustedPublisher
```

This makes the machine trust anything signed with that certificate. Remove both entries afterwards with `certlm.msc`. Importing is optional: the thumbprint check above already confirms who signed the file. Publish test-signed builds only as described in [security boundaries](security.md#installed-release).

## Install

Run `JARVIS_<version>_x64-setup.exe`, or `/S` for a silent install. Open JARVIS from the Start menu. On first start the assistant records the data format in `data\format.json`.

Check the program files at any time:

```powershell
$jarvis = "$env:LOCALAPPDATA\JARVIS"
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.release verify
```

Use the same form for every command below, run from any folder. `verify` reports missing, changed or unexpected files. Reinstall the same release to repair them. Verification detects damage and incomplete installs. It cannot detect a program that rewrote both a file and the manifest.

## Installed voice and application control

Starting with 1.1.0, **Talk** and **Do** use the embedded runtime. No development checkout is required. Open a normal PowerShell window and check the speech engine.

~~~powershell
$python = "$env:LOCALAPPDATA\JARVIS\runtime\python.exe"
& $python -B -m apps.backend.voice.whisper status
~~~

Without a verified model, status exits 1 and the panel uses Windows speech. To enable Whisper, choose **one** setup command. The first imports an existing model from a local file. Replace the example path with your own. The second contacts Hugging Face to download about 190 MB. Neither setup path uses the microphone.

~~~powershell
& $python -B -m apps.backend.voice.whisper import "C:\Models\ggml-small.en-q5_1.bin"
# Alternatively, request the download
& $python -B -m apps.backend.voice.whisper fetch
~~~

Run status again. The next Talk turn uses the verified model for wake and dictation. To return to Windows speech, close JARVIS and move the model out of <code>%LOCALAPPDATA%\com.wilsoftlabs.jarvis\models\whisper</code>. The model survives program upgrades and default uninstall. Deleting application data removes it too. Reimport or fetch again to repair a damaged copy.

No apps are registered on first install. List current grants or review a registration in an interactive terminal.

~~~powershell
& $python -B -m apps.backend.hands list
& $python -B -m apps.backend.hands register notepad
~~~

Read the requested permissions before accepting. With local Qwen available, enter a task and choose **Do**. Review each proposed step. Declining ends the task. To revoke the grant, run `& $python -B -m apps.backend.hands remove notepad`. A dictated question still requires a separate click for review.

## Use the installed commands

The desktop assistant, the emergency stop and the memory, tools, automation and release commands work in an installed release. The control, agent, browser, voice and perception panels use Tkinter, which the bundled runtime does not include. Run those from a development checkout.

```powershell
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.emergency stop
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.emergency clear
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.release status
```

## Upgrade

1. Exit JARVIS from the tray. Stop the automation runner if you started it.
2. Run the newer installer. It replaces program files and keeps data.
3. Open JARVIS. Before first use, it copies your data to `backups\<time>-<previous version>-f<format>` and then runs any data migrations.

## Roll back

1. Exit JARVIS from the tray.
2. Uninstall 1.1.0 with **delete application data unchecked**. A silent uninstall uses /S alone. This removes the newer workers and native libraries that the 1.0.0 installer cannot identify. Installing 1.0.0 directly over 1.1.0 leaves unexpected files and fails integrity verification.
3. Install the previous verified release and run its integrity check. On first start the earlier release backs up the current data the same way.
4. If the panel shows **Data unavailable**, the newer release changed the data format. Restore the backup made before the upgrade:

```powershell
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.release backups
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.emergency stop
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.release restore <name>
& "$jarvis\runtime\python.exe" -E -s -B -m apps.backend.emergency clear
```

`restore` needs the emergency stop latched, an interactive terminal and the word `RESTORE`. It saves the data it replaces as another backup first. Data changed after that backup was taken is not in it.

Keep the previous installer until you are sure you will not roll back. Backups are never deleted automatically. Remove old folders from `backups\` yourself when they are no longer needed. They contain your memory text and job details in plain form.

## Uninstall

Use **Settings > Apps > Installed apps > JARVIS > Uninstall**. The uninstaller asks whether to delete application data. It is unticked by default, which keeps data for a later reinstall. Ticking it removes `%LOCALAPPDATA%\com.wilsoftlabs.jarvis`, including backups and the WebView profile. Silent forms:

```powershell
& "$jarvis\uninstall.exe" /S                    # Keep data
& "$jarvis\uninstall.exe" /S /DELETEAPPDATA     # Delete data too
```

Ollama and its models are separate programs. Remove them separately if you no longer need them.

## Recovery

| Symptom | Action |
|---|---|
| `verify` reports changed or missing files | Reinstall the same release |
| Panel shows **Data unavailable** | Install the newer release again, or restore a backup as above |
| Panel shows **Emergency stop active** | Check for partial effects, then run `emergency clear` |
| Assistant does not open | Another instance is running. Use its tray icon, or end it in Task Manager |
| Upgrade stopped part way | Run the same installer again. Data is not touched by the installer |
