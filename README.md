# JARVIS · Wilsoft Labs

The Phase 01 foundation runs offline with Python, uv, Pydantic, SQLite, asyncio and structured logging. Phase 02 adds a standalone Windows picker for one-window perception. The optional backend still provides local text generation and HTTP endpoints. See the [stack matrix](docs/phases/phase-01.md) and [roadmap](docs/ROADMAP.md).

## Windows setup

Use PowerShell from the repository root with Git and 64-bit Python 3.12–3.14. This project was tested on Python 3.14.11. uv uses installed interpreters only. Use [uv](https://docs.astral.sh/uv/getting-started/installation/) on PATH or bootstrap it locally once with an installed Python as shown below. The local bootstrap is already present on the development machine.

```powershell
# Only when uv is missing from both PATH and .tools
py -3.14 -m pip install --only-binary=:all: --no-deps --target .tools uv==0.13.17

# For a project-local uv, apply this in each new PowerShell session
$env:Path = "$PWD\.tools\bin;$env:Path"
uv --version
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1
uv run --locked python -m apps.backend.core
```

Use the installed Python minor version for the bootstrap. Setup syncs from uv.lock, preserves existing packages and creates .env only when missing. The explicit core check validates configuration and upserts the latest version and UTC check time into ignored data/foundation.sqlite3. No server, AI model or UI is needed.

## Choose a model

On the first desktop launch after this update, choose **Local** for Qwen3-VL through Ollama or **API** for a hosted model. Change it later under **Settings → Answer model**. Select OpenRouter, OpenAI, Anthropic, Google Gemini, DeepSeek, xAI (Grok), Mistral or Groq. Paste your key into the masked field. A recognizable format starts a read-only check with that provider. For ambiguous formats, select the provider and click **Check with…**. Green means that the key check succeeded and Jarvis found a text model. Choose a listed model and click **Save key and use model**. Jarvis checks again before saving. Model listings cannot guarantee generation access, quota or billing status. Windows Credential Manager keeps one key per provider. Remove keys from the same panel.

Review a typed question and check the destination before **Send once**. Providers may charge for requests. OpenRouter forwards prompts to a model host. The chosen model also answers spoken questions, without review, unless you clear **Answer spoken questions with…** in Settings. Screen capture and app tasks stay local. Use local Qwen for typed screen requests. See the [model guide](docs/phases/phase-38.md).

## Phase 37 - Start app tasks by voice

Register apps first (`uv run --locked --extra backend python -m apps.backend.hands register notepad`). Then say “Open Notepad and type hello” with Talk or hands-free. JARVIS brings the panel forward and plans the steps. You approve each step with a click. See the [Phase 37 guide](docs/phases/phase-37.md).

## Phase 36 - Ask JARVIS to look

Say or type “Look at my screen” or “Look at my screen and tell me what the error says”. JARVIS captures the window you are using once, in memory, and asks the local model about it. It skips its own panel. On this hardware an answer takes about a minute. See the [Phase 36 guide](docs/phases/phase-36.md).

## Phase 35 - Talk without a wake phrase

Press **Talk**, wait for **Speak now**, and ask your question. The meter shows the input level during capture. Talk sends a recognized question directly to the model chosen for voice and speaks the reply. No review is needed. It leaves typed drafts alone. Use **Mute** to stop. For the old two-step flow, enable **Require “Hey Jarvis”** for this session. The [Phase 35 guide](docs/phases/phase-35.md) covers recognition feedback and troubleshooting. This change is in the development build.

Choose **Enable “Hey Jarvis”** once on the home screen to listen now and automatically on future launches. For this session alone, use **Settings → Hands-free this session**. The hands-free meter shows live microphone input. Say “Hey Jarvis”, pause for “Yes?” and ask when the panel says **Speak now**. If the meter stays flat, check the Windows default microphone and input volume. The more sensitive detector can also respond to similar sounds. JARVIS keeps listening for the name in the tray until you say “stop listening”, press Esc or Mute, or use the tray item **Mute microphone and stop hands-free**. Mute ends this session. Disable **Start hands-free on launch** in Settings to prevent future starts. Anyone nearby can trigger spoken answers and screen descriptions while listening is enabled.

For a spoken clock answer, press **Talk** and ask “What time is it?” or “Hey Jarvis, what’s the time?” JARVIS uses the PC clock. To hear reviewed typed answers too, check **Read typed replies**. This setting starts off each session.

## Phase 34 - Test draft protection on Windows

The local test-signed installer is `build/release/1.1.4/JARVIS_1.1.4_x64-setup.exe`.
It includes the draft chooser. Use the [1.1.4 guide](docs/phases/phase-34.md)
to verify the files, set up Whisper in a separate test account and roll
back to 1.1.3. After setup, run all eight operator checks from the checkout.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.4 --run
```

## Phase 33 - Keep a typed draft when using Talk

In the 1.1.4 installer, a spoken question fills an empty box. If
you already typed something, review the transcript above your draft.
Choose **Keep draft** to keep your latest edits or **Use dictation** to
replace them. Neither choice sends anything. See the
[draft guide](docs/phases/phase-33.md). The 1.1.3 installer predates this change.

## Phase 32 - Windows voice recovery test release

The local test installer at `build/release/1.1.3/JARVIS_1.1.3_x64-setup.exe`
includes the Phase 31 voice changes. See the [release guide](docs/phases/phase-32.md)
for file checks, setup in a separate test account and rollback to 1.1.2.
After setup, run the guided microphone check from that account.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_talk.py --candidate 1.1.3 --run
```

## Phase 31 - Recover from an interrupted voice turn

The development desktop now suggests a next step based on where voice
stopped. For example, if transcription stops, try a shorter question or
type it. A broken control pipe cancels the worker turn. Press Talk to
start again. See the [recovery guide](docs/phases/phase-31.md).
The 1.1.2 test installer predates this change.

## Phase 30 - Check Talk with your microphone

After setting up 1.1.2 and importing Whisper in a separate Windows test
account, run this from the trusted checkout in an interactive terminal.

```powershell
.venv\Scripts\python.exe -I -B scripts/check_talk.py --run
```

The [guided check](docs/phases/phase-30.md) verifies installed files, then
asks you to use Talk and record six observations. Only the desktop app
opens the microphone when you press Talk. Results stay under `build/`.

## Phase 29 - Test the Windows voice update

The local test installer is `build/release/1.1.2/JARVIS_1.1.2_x64-setup.exe`.
It includes the Talk startup, quiet speech and prompt fixes. Use a separate
Windows test account. The [Phase 29 guide](docs/phases/phase-29.md) covers
the offline checks, physical microphone test and rollback to 1.1.1.
This candidate is test-signed only.

## Phase 28 - Verify release files from a trusted checkout

Run `.venv\Scripts\python.exe -I -B scripts/check_payload.py --staged`
to check the 1.1.0 and 1.1.1 test packages and their staged program files.
The [verification guide](docs/phases/phase-28.md) also covers checking a
single program directory without running its Python interpreter.

## Phase 27 - Check Windows packaging offline

Run `./scripts/ci.ps1 -Check Signing` with the [prepared Windows toolchain](docs/phases/phase-27.md)
to exercise all eight Tauri and NSIS signing callbacks on a disposable
unsigned build. This check uses no signing key and installs nothing.

## Phase 26 - Windows signing workflow

Use the [offline signing plan](docs/phases/phase-26.md) to check production
arguments without opening the certificate store or contacting a timestamp
service. The existing 1.1.1 candidate remains test-signed. Live signing and
distribution still require approval.

## Phase 25 - Release review

Run `python -B -m scripts.review_release --preflight` to check the local 1.1.1 test candidate and 1.1.0 rollback artifacts against the recorded hashes. See the [review guide](docs/phases/phase-25.md) for the offline lifecycle, checks and outstanding decisions. This command never installs or publishes anything.

## Phase 24 - Windows candidate verification

The [Phase 24 checks](docs/phases/phase-24.md) cover battery performance and the separate 1.1.1 test installer. The test build uses the existing local certificate and is intended only for disposable machines. The source version remains 1.1.0.

## Phase 23 - Runtime performance

For accelerated search of large local memory stores, include the optional `memory` extra alongside `backend`. Existing databases need no migration. Run `uv run --locked --extra backend --extra memory python -B -m scripts.bench_budgets` with the approved local models available. The concurrent test uses generated speech and monitor geometry. See [Phase 23](docs/phases/phase-23.md) for measurements and scope.

## Phase 22 - Voice recovery

With **Require “Hey Jarvis”** enabled, wait for **Say “Hey Jarvis”**.
Whisper can also accept the name and question in one breath.

If Talk reports that the microphone cannot open, check the Windows default
input and desktop microphone permission. For **No speech detected**, check
the input volume and wait for the listening prompt before speaking.
The [voice troubleshooting guide](docs/phases/phase-22.md)
also covers a startup failure that can occur before capture begins.

If the microphone disconnects or a turn stalls, wait for the microphone indicator to switch off, check the Windows default input and press **Talk** again. JARVIS never retries capture automatically. The development build answers spoken questions directly. See [Phase 22](docs/phases/phase-22.md) for verification and performance results.

## Phase 21 - Windows continuous integration

The [Windows workflow](.github/workflows/windows.yml) checks pull requests, pushes and merge queues. With the development dependencies and Rust toolchain ready, run `powershell.exe -NoProfile -File scripts/ci.ps1` to check Python, the desktop, Rust and headless Edge locally. Installer testing runs separately on disposable Windows machines. See [Phase 21](docs/phases/phase-21.md) for setup, scope and evidence.

## Phase 20 - Windows release integration

JARVIS 1.1.0 packages the redesigned desktop, single-turn voice, approved application control and the Whisper runtime. Phase 20 is **100% complete** for the local test-signed build. All 60 offline Sandbox checks and the separate standard-user application control check passed. Follow the [deployment guide](docs/deployment.md#installed-voice-and-application-control) to select a verified local model and register apps. See [Phase 20](docs/phases/phase-20.md) for the acceptance checks.

## Phase 19 · Local Whisper dictation

Spoken questions are now transcribed on this PC by a local Whisper model instead of Windows dictation, which misheard real voices. Install it once with `scripts\setup.ps1 -Backend -Voice`, which fetches a pinned 190 MB model and checks its SHA-256. Audio stays in memory, and the panel shows **Mic off · transcribing…** while it works. The wake phrase, commands, review and stop work as before. Without the model, Windows dictation is used. Phase 19 is **100% complete** with generated speech and the real microphone device. Confirmation with the operator's own voice remains. See the [Phase 19 guide](docs/phases/phase-19.md).

## Phase 17 · Approved application control

The assistant can now act in applications you register. Register Notepad or Calculator at a terminal (`uv run --locked --extra backend python -m apps.backend.hands register notepad`), then type or dictate a request and select **Do**. Local Qwen proposes up to ten steps. You approve each one in the panel while its control is outlined on screen, and the review shows every character to be typed. JARVIS acts only on windows it opened in that task, never on shells, password fields or elevated windows. Office programs are limited to navigation. Phase 17 is **100% complete** on real Notepad and Calculator windows. Ctrl+Alt+F8 stops a running step within 32 ms. See the [Phase 17 guide](docs/phases/phase-17.md).

## Phase 16 · Voice in the assistant

The floating assistant can now listen. Select **🎙 Talk** and follow the prompt. Time, date, hello and help are answered on this PC. Phase 16 used a transcript review. See Phase 35 for direct spoken answers. **■ Mute**, Esc and the emergency stop close the microphone at once. **Speak replies aloud** is off by default. Phase 16 is **100% complete** with generated audio. Physical microphone checks remain for the operator. See the [Phase 16 guide](docs/phases/phase-16.md).

## Phase 15 · Production release

JARVIS 1.0.0 builds as a signed per-user Windows installer with its own Python runtime. Installed data lives in your user profile, apart from the program, so upgrades, rollbacks and uninstalls never touch it unless you choose. Each release change backs the data up first. Phase 15 is **100% complete**: install, upgrade, rollback and uninstall passed on a fresh Windows Sandbox. Agreed release budgets are met on mains power. Current builds are test-signed. See the [deployment guide](docs/deployment.md) and the [Phase 15 guide](docs/phases/phase-15.md).

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\release_cert.ps1
uv run --locked python -B -m scripts.build_release
uv run --locked python -B -m scripts.bench_release
```

## Phase 14 · Performance and security

Phases 01–14 are each **100% complete** for their documented implementation scope. See the [roadmap](docs/ROADMAP.md) for verification limits.

One emergency stop now halts every JARVIS window, CLI and background runner. Ctrl+Alt+F8, a STOP button, the tray item or the command below latches it. It stays on, even after restarts, until you clear it at a terminal. Agreed performance budgets are measured by one script.

```powershell
uv run --locked python -B -m apps.backend.emergency stop
uv run --locked python -B -m apps.backend.emergency clear
uv run --locked --extra backend python -B -m scripts.bench_budgets
```

See [budgets, the shared stop and the audit](docs/phases/phase-14.md).

## Phase 13 · Proactive automation

Schedule reminders and read-only workspace search counts once, at an interval, daily or when a file changes. Each job needs you to type APPLY, and jobs run only while `run` is active in your terminal. Pause, quiet hours, cancel and revoke stop them. A job runs at most once per occurrence, even across restarts. Jobs live in ignored data/automation.sqlite3.

```powershell
uv run --locked python -B -m apps.backend.automation add "Stand up" --notify "Stretch and drink water" --every 60
uv run --locked python -B -m apps.backend.automation quiet 22:00 07:00
uv run --locked python -B -m apps.backend.automation run
```

See [triggers, controls and checks](docs/phases/phase-13.md).

## Phase 12 · Professional tools

Work on Excel, Word, PDF and code files inside one folder you choose. Every change shows a review and needs you to type APPLY. Each change can be undone. Approved MCP connectors listed in data/connectors.json can be called, and workspace files are sent only to tools you approved for that. PDF text needs the `documents` extra.

```powershell
uv run --locked python -B -m apps.backend.tools --workspace C:\path\to\project xlsx-set budget.xlsx B4 1300 --number
uv run --locked python -B -m apps.backend.tools --workspace C:\path\to\project history
uv run --locked python -B -m apps.backend.tools --workspace C:\path\to\project undo <change>
```

See [workspace rules, connectors and checks](docs/phases/phase-12.md).

## Phase 11 · Memory system

Save preferences you approve, search them later by words or meaning, and forget them with their index entries. Memory stays in ignored data/memory.sqlite3. Text that looks like a credential is refused. The supervised agent panel can also save a task outcome, without the note text, when you tick its history box.

Search by meaning uses the backend extra and the digest-pinned `qwen3-embedding:0.6b` model in local Ollama. Obtain permission before running `ollama pull qwen3-embedding:0.6b` on another machine. Without it, or with `--no-semantic`, search uses full-text only.

```powershell
uv run --locked --extra backend python -B -m apps.backend.memory remember "Use metric units for weather"
uv run --locked --extra backend python -B -m apps.backend.memory search "what temperature scale should you use"
uv run --locked --extra backend python -B -m apps.backend.memory forget 1
```

See [memory scope, evaluation and checks](docs/phases/phase-11.md).

## Phase 10 · Real-time multimodal engine

Measure concurrent screen, audio, reasoning and action streams with bounded queues and interruption. No microphone, window capture or control is used. Add `--extra backend` and `--model` to include local Qwen, and `--runs 3` for medians. The supervised agent dispatches through the engine. Its **Interrupt step** button and Esc end a task without the emergency lock.

```powershell
uv run --locked python -B -m scripts.bench_realtime --seconds 20
```

See [engine design and results](docs/phases/phase-10.md).

## Phase 09 · Visual overlays

In the perception picker, select a safe window and choose **Guide once (pixels + controls)**. Switch back within five seconds. Unique native controls are highlighted one at a time with a drawn JARVIS pointer. Your mouse keeps working through the overlay. **Ctrl+Alt+F9** advances and **Ctrl+Alt+F10** ends the guide. The desktop assistant's **Guide** button opens a short panel tour. See [overlay scope and checks](docs/phases/phase-09.md).

## Phase 08 · Desktop application

After [desktop setup](docs/phases/phase-08.md), launch the floating Windows assistant from the repository root.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\desktop.ps1
```

Enter a question and choose **Review**. Approve once to send it to the local Qwen model or choose **Deny**. Drag the header to reposition. Esc dismisses to the tray and cancels the turn. Left-click the tray icon to reopen. Right-click for emergency stop or exit. The Python web server is unnecessary.

Since [Phase 18](docs/phases/phase-18.md) the panel shows a real-time 3D core that follows what JARVIS is doing: idle, listening, thinking, speaking, executing, awaiting approval, success, error or disconnected. A short startup sequence shows the real host checks; press any key to skip it. The sliders button opens **Settings**: graphics quality, motion and the startup sequence. **Performance** (default) animates while JARVIS works and holds a still frame a few seconds after it goes calm, so it costs about as much as the old panel. Balanced and Cinematic keep moving and use up to a quarter or half a CPU core more. With reduced motion, a software renderer or no WebGL, the core is a still image. Check the view without the host:

```powershell
npm.cmd test --prefix apps/desktop
uv run --locked --extra browser python -B -m scripts.check_view --out <folder>
```

## Phase 07 · Voice intelligence

```powershell
.\.venv\Scripts\python.exe -B -m apps.backend.voice
```

The panel opens muted. Choose **Enable microphone once · commands**, wait for **Listening**, say **Hey Jarvis**, then wait for the next prompt before asking **What time is it?** Press Esc in the panel to interrupt. The optional local AI mode asks you to review the transcript before sending it to Ollama. See [voice setup, privacy and tests](docs/phases/phase-07.md).

## Phase 06 · Browser intelligence

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1 -Browser
.\.venv\Scripts\python.exe -B -m apps.backend.browser
```

Requires installed Microsoft Edge. Close other JARVIS control panels to free Ctrl+Alt+F8. Enter a synthetic note and review the three actions individually. The [browser workflow](docs/phases/phase-06.md) opens a disposable headless context and handles the form and receipt locally. No live destination is enabled.

## Phase 05 · Autonomous agent

```powershell
uv run --locked python -m apps.backend.agent --dry-run
uv run --locked python -m apps.backend.agent
```

The first command prints a sample plan. The second opens the [supervised agent](docs/phases/phase-05.md). Close the Phase 03 controller first so Ctrl+Alt+F8 is available. Use a synthetic note and preview the plan. Each step requires your approval. Only a new disposable practice pad is supported.

## Phase 04 · Visual intelligence

Run `uv run --locked python -m apps.backend.perception`, select a safe window as described below and choose **Locate once (pixels + controls)**. Switch back within five seconds. This reads the entire window in memory and reports unique, visually supported control bounds. It cannot click a match. See [visual intelligence](docs/phases/phase-04.md).

## Phase 03 · Computer control

```powershell
uv run --locked python -m apps.backend.control
```

On Windows, choose **Launch practice pad**, click **Review one action** and confirm. Each subsequent operation requires separate approval. Try the checkbox, text entry, scrolling and window controls. **Move pointer** moves your real mouse pointer. **Ctrl+Alt+F8** stops the session. Close the pad separately to discard edits. Only the bundled pad is supported. See [scope and verification](docs/phases/phase-03.md).

## Phase 02 · Computer perception

```powershell
.\.venv\Scripts\python.exe -B -m apps.backend.perception
```

Click **Select in 5s**, switch to a safe window and wait. Return to the picker to confirm its identity, choose one controls inspection or pixel preview and switch back to that window within five seconds. **Cancel / clear** discards the result. The picker uses Windows PowerShell 5.1 and Tkinter. It has no API route and never sends content to a model. See [instructions, privacy limits and tests](docs/phases/phase-02-perception.md).

## Optional local inference backend

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1 -Backend
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\dev.ps1
```

The script policy applies only to the child process. Stop the server with Ctrl+C. Restart after editing configuration.

## Ask JARVIS locally

With [Ollama](https://ollama.com/download/windows) running on its default loopback port and [Qwen3-VL 2B Instruct](https://ollama.com/library/qwen3-vl:2b-instruct) installed, open PowerShell in this folder and run the following. The terminal calls the local provider directly and works independently of the web server.

```powershell
uv run --locked --extra backend python -B -m apps.backend.chat
```

Type one question per line. Prefix a question with `/think ` to allow a longer answer of up to 768 tokens. The instruct model has no separate thinking mode. Each turn starts fresh. Ctrl+C cancels and exits. Use `/exit` between questions. Output is untrusted text. The model cannot run commands or inspect your PC. Avoid sensitive input on shared consoles.

For another machine, obtain permission before downloading weights with `ollama pull qwen3-vl:2b-instruct` (about 1.9 GB). Setup never downloads them. Check the reviewed digest in [inference.py](apps/backend/inference.py) if the tag changes. See the [local inference guide](docs/phases/phase-02.md) for the optional authenticated API, limits, benchmark and cancellation semantics.

## Configuration

Explicit Python constructor arguments take precedence over process variables, then the repository .env file, then defaults. An absent file is allowed. A present file is validated before overrides. Use UTF-8, one declaration per line, with optional whitespace, export prefix, quotes, blank lines and # comments. Keys are case-insensitive. Bare, empty, duplicate, unknown, invalid and malformed declarations stop startup. No variable expansion is performed. Keep all values nonsensitive. APP_NAME, APP_VERSION and APP_ENV are public. See [configuration policy](docs/security.md).

| Key | Default | Allowed |
|---|---|---|
| APP_NAME | JARVIS | 1–64 printable characters without interpolation expressions |
| APP_VERSION | 0.1.0 | Three numeric components |
| APP_ENV | development | development, test, production |
| APP_HOST | 127.0.0.1 | 127.0.0.1 or ::1 |
| APP_PORT | 8765 | 1–65535 |
| LOG_LEVEL | INFO | DEBUG, INFO, WARNING, ERROR, CRITICAL |

## Verification

```powershell
uv lock --check
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m pytest -q -W error
# Include the optional backend and its real loopback tests
uv run --locked --extra backend python -m pytest -q -W error
```

On a clean foundation installation, three backend test modules skip when FastAPI is absent. Use the full command before releasing API changes. No live model or running server is needed. With the API running, check [health](http://127.0.0.1:8765/health) and [status](http://127.0.0.1:8765/api/v1/status) at the configured address.

## Repository and maintenance

- `apps/backend` contains the FastAPI factory and Uvicorn launcher. `api` owns HTTP contracts and `core` owns Pydantic Settings and JSON logging.
- `scripts` contains PowerShell entry points. `tests` uses pytest and HTTPX.
- `pyproject.toml` defines dependencies. Follow the [uv lock workflow](docs/architecture.md#refreshing-the-lock) and review [ADR 003](docs/decisions/ADR-003.md).
- The [Phase 01.1 guide](docs/phases/phase-01.1.md) is historical. Its Git manifest predates the local inference files.
- Read [engineering rules](AGENT.md), [system design](DESIGN.md) and [ADR 001](docs/decisions/ADR-001.md) before contributing.

Run as a standard user. Local processes can read both endpoints without authentication. Keep the listener on loopback and do not proxy it externally. Keep credentials out of .env, responses, logs and Git. No telemetry exporter, model download or external service is required at runtime.
