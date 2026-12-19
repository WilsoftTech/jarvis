# Current architecture and operations

[DESIGN.md](../DESIGN.md) owns the long-term design. [ADR 001](decisions/ADR-001.md) records why the single-process Windows backend was chosen. [ADR 002](decisions/ADR-002.md) covers local inference. The [roadmap](ROADMAP.md) describes planned work. This document describes the existing runtime.

```mermaid
flowchart LR
  subgraph Operator
    File[Optional UTF-8 .env] --> Validate
    Env[Process variables] --> Validate
  end
  subgraph Process[Standard-user backend]
    Validate[Strict validation] --> Check[Offline check via asyncio]
    Check --> DB[(SQLite latest check)]
    Check --> Filter
    Validate --> Launch[Optional API launcher]
    Launch --> Server[Uvicorn on loopback]
    Launch --> Public[Frozen public metadata]
    Public --> API[FastAPI read-only routes]
    Server --> API
    Server --> Auth[Optional session token gate]
    Auth --> Ask[Validated prompt]
    Ask --> Provider[Local inference adapter]
    Server --> Filter[Event allowlist]
    API --> Filter
  end
  Local[Unauthenticated local clients] --> Server
  API --> Local
  CLI[Interactive terminal] --> Provider
  React[Embedded React view] --> Native[Tauri session and tray]
  Native -->|Approved one-turn pipe| Python[Python desktop worker]
  Native -->|One voice turn pipe| VoicePipe[Python voice worker]
  VoicePipe --> Wake
  VoicePipe -->|Question for review| React
  Python --> Provider
  Voice[One-turn panel] --> Wake[Local wake recognition]
  Wake --> Commands[Command grammar]
  Wake --> Dictation[English dictation]
  Dictation --> Review[Transcript review]
  Review --> Provider
  Commands --> Speech[Windows speech synthesis]
  Provider -->|Voice turn only| Speech
  Provider --> Ollama[Trusted local Ollama]
  Filter --> Console[Console]
  Panel[Local control panel] --> Gate[One-time approval]
  Goal[Operator practice goal] --> Plan[Deterministic planner]
  Plan --> Preview[Dry run]
  Plan --> Task[Single-use task worker]
  Task --> Gate
  Stop[Independent hotkey listener] --> Gate
  Gate --> Win32[Windows adapter]
  BrowserPanel[Local browser reviews] --> Gate
  Gate --> Edge[Offline disposable Edge context]
  Edge --> Routes[In-memory form and receipt]
  Win32 --> Pad[Disposable practice process]
```

The [control panel](phases/phase-03.md) has its own process and no backend client. `control/gate.py` validates and serializes proposals. `control/windows.py` resolves the live child process and verifies native outcomes. `control/pad.py` provides native Windows controls in a separate Tk window. The picker grants no control permission.

## Foundation and optional services

The [Phase 01 matrix](phases/phase-01.md) and [ADR 003](decisions/ADR-003.md) supersede earlier pip instructions. uv resolves one project. The default development environment includes pytest and Ruff. The runtime uses Pydantic, pydantic-settings and python-dotenv. Raw dotenv bindings preserve parse errors and duplicates before interpolation. Recheck the parser when upgrading. SQLite, asyncio and JSON logging use Python's standard library.

The optional backend extra adds FastAPI, Uvicorn and HTTPX. The status endpoint retains the earlier local inference milestone value `phase: 2`. It does not report perception readiness. The public service identifier stays jarvis. Ollama and model weights are external and optional.

## Desktop application

`apps/desktop` holds the npm and Cargo projects. TypeScript checks the React view and esbuild bundles assets for Tauri. The Rust session stores the review number, text, deadline and cancellation pipe. The view polls the session over local IPC. The tray handles dismissal, restoration, emergency stop and exit independently of React. The approved worker in `apps/backend/desktop.py` reuses the Python provider. See [build steps](phases/phase-08.md) and [ADR 010](decisions/ADR-010.md).

esbuild splits the view into an entry bundle and a lazily loaded Three.js chunk and bundles the WOFF2 fonts. `npm test` runs the pure view tests with Node's built-in runner. `scripts/check_view.py` serves the built view to headless Edge with a stub host to check every state, accessibility and the fallbacks, and with `--measure` reports main-thread cost per quality mode. `scripts/measure_view.py` measures the real WebView2 of the debug build, per process type, and times warm Qwen answers with the animated and still core. See [Phase 18](phases/phase-18.md).

## Desktop voice turns

`apps/desktop/src-tauri/src/voice.rs` holds the microphone stage, the turn number and the latest result. `shell.rs` starts `voice/pipe.py` with the same fixed-module launch as the inference worker and reads at most 64 KiB of allowlisted lines from it. Closing the pipe cancels the turn. The worker wraps the Phase 07 `operate` adapter in the shared stop's `guarded`. See [Phase 16](phases/phase-16.md) and [ADR 018](decisions/ADR-018.md).

## Local voice session

`voice/session.py` owns a single asyncio task. The Tk panel displays microphone state and drives cancellation. `voice/windows.py` starts a short-lived PowerShell child for each recognition or synthesis operation. Private pipes carry JSON. The child releases its audio input before the session advances. The parent kills and waits for an unfinished child on cancellation or timeout. Late results cannot start another stage after mute. See [ADR 009](decisions/ADR-009.md).

## Isolated browser workflow

The optional browser extra supplies Playwright. The panel runs independently of the agent, picker and API. `browser/policy.py` enforces order, approval expiry and exact request matching using the shared `ApprovalGate`. `browser/workflow.py` launches installed Edge and validates the form and receipt. The route handler fulfills allowed requests from memory and aborts other requests. See [ADR 008](decisions/ADR-008.md).

## Supervised task execution

`agent/task.py` builds an immutable sequence from a validated note and two options. The command-line dry run exits before Windows imports. The [interactive agent](phases/phase-05.md) uses a worker thread and queues a separate review for each step. The panel signals only the current review. The gate enforces the earlier of its own deadline and the task deadline, including within typing. The Windows adapter can repeat one failed observation after checking identity again. A mismatch or uncertain dispatch ends the task. See [ADR 007](decisions/ADR-007.md).

## Standalone Windows perception

```mermaid
flowchart LR
    User --> Picker[Local Tk picker]
    Picker --> Selection[Foreground identity and geometry]
    Selection --> Approval[User chooses one operation]
    Approval --> Worker[Bounded PowerShell worker]
    Worker --> UIA[UI Automation metadata]
    Worker --> Window[PrintWindow preview]
    UIA --> View[Temporary local view]
    Window --> View
    Worker --> Combined[Explicit visual read]
    Combined --> Evidence[Stable controls and edge counts]
    Evidence --> Locate[Python ambiguity checks]
    Locate --> View
```

**Guide once** schedules a combined read with native child handles. `perception/visual.py` filters the unique matches into steps. The session then starts a second worker that compiles `perception/Guide.cs` and runs the click-through overlay until it ends or is revoked. See [Phase 09](phases/phase-09.md) and [ADR 011](decisions/ADR-011.md).

Each read uses a separate child process with a private stdin/stdout pipe. The session serializes operations, rechecks the selected target and drops late results on revocation. The picker and worker are separate from the API, SQLite, model provider and control panel. The visual read returns counts and control metadata to `perception/visual.py`. Preview and controls-only reads remain independent. See [ADR 004](decisions/ADR-004.md) and [ADR 006](decisions/ADR-006.md).

## Real-time coordination

`realtime/engine.py` holds per-source queues, one pending action slot and an epoch counter on a single event loop. `realtime/sources.py` adapts the existing perception worker and fixture speech recognition. `realtime/resources.py` reads Windows process counters. Interruption runs cancel hooks and cancels tracked tasks, which kill their child processes. `realtime/coordinator.py` hosts the engine on a private loop thread for synchronous callers. The supervised agent panel and `scripts/bench_realtime.py` use it. See [Phase 10](phases/phase-10.md) and [ADR 012](decisions/ADR-012.md).

## Local memory

`memory/store.py` keeps opt-in records in data/memory.sqlite3 with owner, scope, origin, expiry and version. Triggers maintain an FTS5 index and remove it and any vectors when a record is deleted. `MemoryView` binds reads and deletes to one owner and a fixed set of scopes. `memory/embedding.py` embeds text with the digest-pinned local model through Ollama in the backend extra. `memory/__main__.py` is the operator CLI. The agent panel writes task history only when its box is ticked. `scripts/test_memory.py` checks restart, isolation and deletion across processes, and `scripts/eval_memory.py` measures retrieval. See [Phase 11](phases/phase-11.md) and [ADR 013](decisions/ADR-013.md).

## Professional tools

`tools/policy.py` extends the single-use approval gate with bindings rebuilt from fresh state before dispatch. `tools/workspace.py` confines paths to one folder and journals reversible changes. `tools/office.py` reads and edits Excel and Word packages in memory. `tools/pdf.py` runs pypdf in a worker process. `tools/coding.py` searches, edits and runs read-only Git. `tools/connectors.py` is a stdio MCP client limited to the operator's registry. `tools/__main__.py` is the operator CLI. See [Phase 12](phases/phase-12.md) and [ADR 014](decisions/ADR-014.md).

## Proactive automation

`automation/schedule.py` computes due times and quiet windows without I/O. `automation/actions.py` validates the allowlisted actions, computes grant digests and runs the read-only work. `automation/store.py` keeps jobs and run claims in data/automation.sqlite3. `automation/runner.py` holds the instance lock, claims due occurrences and rechecks controls before dispatch. `automation/notify.py` shows toasts through `toast.ps1` or prints to the console. `automation/__main__.py` is the operator CLI. `scripts/test_automation.py` checks restart, pause, quiet hours, cancellation and revocation across processes. See [Phase 13](phases/phase-13.md) and [ADR 015](decisions/ADR-015.md).

## Shared emergency stop and budgets

`emergency.py` latches, watches and clears data/emergency.stop. `SharedStop` links a process's stop event to it, and `guarded` cancels awaited work. The hotkey listener in `control/windows.py`, the tools, memory and automation CLIs, the runner, the voice and perception panels, the private HTTP route, terminal chat and the Rust shell all check it. `scripts/test_emergency.py` exercises it across processes, `scripts/bench_budgets.py` measures the agreed budgets and `tests/test_security_audit.py` audits the backend statically. See [Phase 14](phases/phase-14.md) and [ADR 016](decisions/ADR-016.md).

## Installed release

`scripts/build_release.py` stages tracked backend source, the embeddable Python runtime and locked runtime packages, writes `app\release.json` with the SHA-256 of each program file, and bundles a signed per-user NSIS installer. In an installed release `core.config.HOME` and the Rust shell's layout point at `%LOCALAPPDATA%\com.wilsoftlabs.jarvis`. The shell runs `release prepare` before the first question, which records the data format and backs up data from another release. `apps/backend/release.py` also provides `verify`, `status`, `backups` and the guarded `restore`. See the [Phase 15 guide](phases/phase-15.md) and the [deployment guide](deployment.md).

## Refreshing the lock

After approving changes to pyproject.toml, run `uv lock` and review the versions, package sources and hashes in uv.lock. Avoid an unrelated upgrade. The lock covers optional packages even when absent from the environment. Keep uv.lock with pyproject.toml in version control. Hashes protect consistency with the reviewed lock and cannot establish publisher trust on their own.

```powershell
uv lock --check
uv sync --locked --inexact --no-build --extra backend --extra browser --extra documents
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --extra backend --extra browser --extra documents pytest -q -W error
```

Omit the extras for the foundation. With an existing environment, inexact sync preserves unrelated installed packages. For isolation tests use a fresh directory. The compatibility script `python scripts/check_lock.py --backend --browser --documents` runs offline checks without installing anything. The archived pip snapshot has no role in resolution.

## Verification

On Windows with Python 3.14.11, a fresh foundation installed 14 distributions without FastAPI, HTTPX, Uvicorn or Ollama. The offline check wrote one SQLite record. 34 tests passed and three optional modules skipped. Adding the backend extra gave 56 passing tests. Older Python targets remain unverified.
