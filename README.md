# JARVIS · Wilsoft Labs

Phase 02 adds stateless, local text generation through Ollama. Use the terminal or enable a private API for a session. Voice, persistent memory and computer control remain planned. See the [roadmap](docs/ROADMAP.md).

## Quick start

Use Windows PowerShell 5.1 or later from the repository root. Install 64-bit [Python for Windows](https://www.python.org/downloads/windows/) with pip, venv and the Python launcher if missing. Python 3.14.11 was verified. Install [Git for Windows](https://git-scm.com/downloads/win) for version control if needed. Health, status and offline tests work without Ollama.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\dev.ps1
```

These commands apply policy to the child process only. Setup creates a local .venv when absent, installs the pinned runtime and test wheels and copies .env.example only if .env is missing. Initial setup needs package access or a populated cache. Activation is optional. Stop the server with Ctrl+C. Restart after editing configuration.

## Ask JARVIS locally

With [Ollama](https://ollama.com/download/windows) running on its default loopback port and [Qwen3 1.7B](https://ollama.com/library/qwen3:1.7b) installed, open PowerShell in this folder and run the following. The terminal calls the local provider directly and works independently of the web server.

```powershell
.\.venv\Scripts\python.exe -B -m apps.backend.chat
```

Type one question per line. Prefix a question with `/think ` for slower reasoning. Each turn starts fresh. Ctrl+C cancels and exits. Use `/exit` between questions. Output is untrusted text. The model cannot run commands or inspect your PC. Avoid sensitive input on shared consoles.

For another machine, obtain permission before downloading weights with `ollama pull qwen3:1.7b`. Setup never downloads them. Check the reviewed digest in [inference.py](apps/backend/inference.py) if the tag changes. See [Phase 02](docs/phases/phase-02.md) for the optional authenticated API, limits, benchmark and cancellation semantics.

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

## Check the API and run offline tests

In a second PowerShell session at the project root, use the configured address.

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/status
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider -W error
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B scripts/check_lock.py
```

GET /health returns status, service and version. GET /api/v1/status returns name, version, environment, phase and status. Tests create their own short-lived loopback listener and synthetic configuration. No running development server or internet is required. Windows must allow local sockets.

## Repository and maintenance

- `apps/backend` contains the FastAPI factory and Uvicorn launcher. `api` owns HTTP contracts and `core` owns Pydantic Settings and JSON logging.
- `scripts` contains PowerShell entry points. `tests` uses pytest and HTTPX.
- `pyproject.toml` defines direct dependencies. Setup installs just the pinned wheels with pip and checks their active dependency graph. Follow the [lock refresh procedure](docs/architecture.md#refreshing-the-lock) when changing declarations. Python 3.12 and 3.13 remain unverified targets. Only Python 3.14.11 was available within the declared range.
- The [Phase 01.1 guide](docs/phases/phase-01.1.md) is historical. Its Git manifest predates the Phase 02 files.
- Read [engineering rules](AGENT.md), [system design](DESIGN.md) and [ADR 001](docs/decisions/ADR-001.md) before contributing.

Run as a standard user. Local processes can read both endpoints without authentication. Keep the listener on loopback and do not proxy it externally. Keep credentials out of .env, responses, logs and Git. No telemetry exporter, model download or external service is required at runtime.
# jarvis
