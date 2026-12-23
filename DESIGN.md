# JARVIS architecture

Wilsoft Labs aims to deliver responsive, private assistance on Windows. Keep normal processing local, make actions visible and reversible where possible, and keep the user in control when a component fails.

## Desktop model selection

The WebView remembers an explicit local choice or a provider and model ID. The Rust session binds the destination to a single reviewed question and returns it with the snapshot. An empty destination uses the existing local worker. An approved API request uses a separate text-only worker with a fixed HTTPS destination. A separate helper manages per-provider Windows credentials over private pipes. Explicit key checks use fixed metadata endpoints. The UI ignores stale results, and the helper rechecks the key and selected ID before a write. See [ADR 044](docs/decisions/ADR-044.md) and [ADR 045](docs/decisions/ADR-045.md). The view passes the opted-in voice route when it starts a turn. The host reports the route of the live worker, and the model label shows it. Hands-free keeps a short conversation in worker memory. See [ADR 047](docs/decisions/ADR-047.md).

## Desktop Talk

The host maps a session checkbox to one fixed worker request, `direct` by default or `wake`. A legacy `listen` request still uses the wake filter. Whisper sends levels derived from each 100 ms PCM buffer. Windows speech reports its own input level. Only the current turn can update the meter, and the host clears it on stage changes. After successful exit, a spoken turn or rejected recognition can show a short preview for eight seconds. Talk authorizes one local spoken answer. After capture, the worker sends a confident question to the existing text-only loopback provider. The mic-off processing stage covers transcription and generation. Fixed commands stay local to the worker. The editor handles typed questions and legacy dictation separately. See [ADR 037](docs/decisions/ADR-037.md) and [ADR 038](docs/decisions/ADR-038.md).

Opt-in hands-free mode uses the fixed `handsfree` request. The home button starts it and remembers the choice. Settings controls this session and future launches separately. A saved opt-in allows one launch attempt after startup with a ready host and no previous voice turn. See [ADR 043](docs/decisions/ADR-043.md). One worker alternates between a wake-only Windows grammar (`standby`), a spoken “Yes?” and one direct turn. It forwards stage events, numeric input levels during wake and question capture, and registered app task requests to the host. A competing grammar filters similar greetings. See [ADR 046](docs/decisions/ADR-046.md). Every standby read sends a heartbeat that renews the session watchdog and event budget. A transcript, reply or out-of-stage level event closes the worker. The session survives dismissal and the tray tooltip reflects it. See [ADR 039](docs/decisions/ADR-039.md).

Talk and the approved desktop question worker share a whole-question matcher for local time. Talk speaks a matched clock answer directly. An approved typed or edited clock question bypasses generation and follows the existing spoken-reply preference. Other questions follow the original input channel, spoken or typed.

## Looking at a window

A fixed phrase routes a Talk, hands-free or approved typed question to `apps.backend.eyes`. A PowerShell child captures the window in use in memory, skipping every ancestor process. Python checks the PNG and sends it once to the pinned model with a vision system text. Voice turns speak a notice, emit a `looking` stage and allow 110 seconds. The host gives that stage 120 seconds and the whole turn 240. See [ADR 041](docs/decisions/ADR-041.md).

## Spoken app tasks

`apps.backend.hands.spoken` treats a Talk or hands-free sentence as a task only when it starts with a fixed action phrase and names a registered app. The worker emits `task <request>` and speaks a confirmation. The Rust host takes the request once, shows the panel and calls the typed **Do** path. Step approval stays a click in the visible panel. See [ADR 042](docs/decisions/ADR-042.md).

## Dictation and the local editor

The desktop view keeps editable text and at most one pending transcript
in React state. A functional state update compares new dictation with the
latest edits. A conflict pauses submission and another Talk turn until
the operator resolves it. Selection stays local. Host approval rules and
the voice protocol are unchanged. Hiding or stopping clears both values.
See [ADR 035](docs/decisions/ADR-035.md).

## Windows test release verification

The [1.1.4 release record](docs/releases/1.1.4.json) pairs the draft
chooser with the 1.1.3 rollback. The offline guest enters synthetic text
in its own installed window and checks that an unavailable microphone
leaves the draft intact. A separate native test exercises both choices
using generated speech and denies the resulting reviews. The operator
guide adds two physical checks for 1.1.4. See [ADR 036](docs/decisions/ADR-036.md).

The [1.1.3 release record](docs/releases/1.1.3.json) identifies both the
test candidate and its 1.1.2 rollback. The build keeps a desktop executable
per version. The installed desktop has its own digest because Tauri sets
the NSIS bundle marker during packaging. The guided Talk checker selects
the digest for the requested version and location. The release review
checks each installed desktop before launching it and requires the installed
worker to cancel a simulated listening turn on loss of its control pipe.
See [ADR 034](docs/decisions/ADR-034.md).

## Voice interruption

The worker treats a failed read on the host control pipe as cancellation.
The Rust host uses the last reported stage for a fixed recovery notice
when a turn fails. The existing notice field carries the message after
worker exit. Muted and stopped turns discard pending text and stay quiet.
No new commands, device retries or permissions are involved.
See [ADR 033](docs/decisions/ADR-033.md).

## Installed voice acceptance

The [Phase 30 guide](docs/phases/phase-30.md) runs from a trusted checkout.
It checks the installed desktop, app, runtime and Whisper model before
and after a manual session. The operator controls Talk and reports each
result. No capture, recognition or desktop commands run in the guide.
Only fixed outcomes, reference hashes, file count, version, timestamp and
approval status go into the local record. See [ADR 032](docs/decisions/ADR-032.md).

The [Phase 29 check](docs/phases/phase-29.md) exercises the installed
Talk worker twice in an offline guest. A simulated input failure must
end the first request without a draft. A new request runs quiet speech
through endpoint detection, local Whisper and the review protocol.
The guest receives no live audio. The physical microphone check stays
separate from automated installer evidence. See [ADR 031](docs/decisions/ADR-031.md).

## Existing foundation and optional API

```mermaid
flowchart LR
  E[Environment and .env] --> S[Validated settings]
  S --> Check[Async offline check] --> DB[(SQLite check metadata)]
  Check --> L
  S --> F[Optional API factory]
  S --> U[Uvicorn]
  C[Local HTTP client] --> U --> F
  F --> H[GET /health]
  F --> V[GET /api/v1/status]
  F --> L[JSON lifecycle and failure events]
```

The standalone foundation uses uv, Pydantic, pydantic-settings, SQLite, asyncio and standard logging. Pytest and Ruff are development tools. [ADR 003](docs/decisions/ADR-003.md) moves the existing Phase 01.1 HTTP implementation into the optional backend. The launcher validates the file before merging process overrides. The factory attaches only an immutable public status model to application state. Runtime binding and logging settings stay with the launcher. Health describes process liveness only. HTTP errors use a detail field. Structured console events contain UTC time, severity and a controlled identifier. Shutdown exits the lifespan context. Only the explicit foundation check writes SQLite metadata. The web service does not require that database.

See [current boundaries](docs/architecture.md), [security invariants](docs/security.md) and the [review record](docs/phases/phase-01.1.md). The roadmap controls sequencing. The following diagram is conceptual. Every future tool call, including those from integrations and schedules, must cross the authorization gate.

## Existing local text provider

The terminal and optional authenticated POST /api/v1/ask use the same asynchronous provider interface. Only the reviewed local Qwen3-VL 2B Instruct artifact is accepted ([ADR 040](docs/decisions/ADR-040.md)). It receives text only. A streaming HTTPX client consumes Ollama output and returns one answer. No prompt history, tool execution, cloud client or external fallback exists. The web service accepts one active generation at a time per process. See [ADR 002](docs/decisions/ADR-002.md).

## Phase 02 computer perception

The [standalone picker](docs/phases/phase-02-perception.md) detects display geometry, selects a foreground window and permits one bounded UI Automation inspection or window preview per confirmation. It runs in the interactive Windows session without an HTTP endpoint or model connection. [ADR 004](docs/decisions/ADR-004.md) records the design and limitations.

## Phase 03 computer control

The [control panel](docs/phases/phase-03.md) runs separately from the picker, inference and HTTP service. Its authorization gate binds one human decision to one operation on the bundled practice pad. An independent hotkey listener can interrupt pending work. [ADR 005](docs/decisions/ADR-005.md) explains why the first adapter has a single allowed application.

## Phase 04 visual intelligence

The [visual locator](docs/phases/phase-04.md) combines a stable accessibility layout with edge evidence from one approved window render. It reports unambiguous control roles and bounds in physical desktop pixels. [ADR 006](docs/decisions/ADR-006.md) describes the inference limits and coordinate mapping.

## Phase 05 supervised agent

The [agent](docs/phases/phase-05.md) translates an operator's practice goal into a bounded sequence of typed actions. Each step uses the Phase 03 gate and native result checks. The planner has no model, picker or API input. [ADR 007](docs/decisions/ADR-007.md) describes recovery and approval boundaries.

## Phase 06 browser intelligence

The [browser panel](docs/phases/phase-06.md) uses the shared one-shot gate for opening, filling and submitting a local form. An offline Edge context accepts only the designated form request and exact approved receipt request. [ADR 008](docs/decisions/ADR-008.md) records profile isolation and the decision to keep live network submissions disabled.

## Phase 07 voice intelligence

The [voice panel](docs/phases/phase-07.md) starts muted. The operator enables a single wake check and one follow-up utterance. English Windows speech services handle recognition and synthesis locally. Commands use a fixed grammar. Open questions require a separate transcript approval before contacting the existing local text provider. Speech has no route to an action executor. [ADR 009](docs/decisions/ADR-009.md) explains the single-turn design.

## Phase 08 desktop application

The [Windows assistant](docs/phases/phase-08.md) embeds a React and TypeScript interface in Tauri 2. The native process holds the one-turn review, owns the tray and starts a private Python inference worker only on approval. The panel has no automation or capture permissions. Phase 16 adds host-owned voice turns, and Phase 17 adds host-owned application-control tasks. [ADR 010](docs/decisions/ADR-010.md) records the development layout and cancellation boundary.

## Phase 16 voice in the assistant

The [assistant](docs/phases/phase-16.md) opens the microphone for one operator-started turn. The Rust host starts a private voice worker that reuses the Phase 07 speech adapter. Fixed commands are answered locally. Dictated questions only fill the question box and keep the Phase 08 review. Speech never approves. Mute, dismissal and the emergency stop close the device. [ADR 018](docs/decisions/ADR-018.md) records the boundary.

## Phase 28 external payload verification

The checkout verifier checks an independently supplied manifest hash before
and after scanning the program directories. It reuses the checkout's bounded
reader pool and manifest rules. The staged check also requires both release
packages to match the tracked record. [ADR 030](docs/decisions/ADR-030.md)
describes the trust assumptions and scope.

## Phase 27 signing callback coverage

The Windows builder checks each NSIS plug-in, the temporary uninstaller
and the versioned installer separately. The desktop has its own verification
before and after packaging. The [offline probe](docs/phases/phase-27.md)
uses the same path checks and records commands in an isolated process.
[ADR 029](docs/decisions/ADR-029.md) explains the different desktop checks.

## Phase 26 Windows signing

The release builder separates offline planning, test packaging and production
signing. A single policy selects the certificate and timestamp service for both
the staged voice libraries and Tauri's Windows signing callback. The builder
hashes the signed payload before packaging and checks it again afterward.
[ADR 028](docs/decisions/ADR-028.md) covers the temporary NSIS uninstaller
and the limits of verification on the build host.

## Phase 25 release review

The optional Sandbox review mode checks both installers, both manifests and the public certificate against [the candidate record](docs/releases/1.1.1.json). The guest records the observed hashes and signature results. The host rechecks the files and compares every expected lifecycle result in order before emitting a short summary. [ADR 027](docs/decisions/ADR-027.md) describes the trust boundary.

## Phase 24 candidate verification

Release verification uses four readers and batches of 128 files. The caller checks manifest membership and collects results in traversal order. No content checks are cached. See [ADR 026](docs/decisions/ADR-026.md).

The offline release lifecycle runs geometry and memory probes for candidates from 1.1.1 onward. The installed interpreter requests two monitor samples and checks the search cutoff across a full batch and a partial batch. Earlier releases retain their original checks. The test version override preserves the previous installer and keeps data format 1.

## Phase 23 runtime performance

The scheduler selects due jobs and active jobs with no timestamp in ID order. It trims run history by ID while retaining separate durable transactions for claiming and completing each job.

The real-time engine lets pull producers wait for their previous observation to leave the queue. The display stream enumerates monitors in an isolated worker at up to 10 Hz. Each synthetic speech stream owns one Windows recognizer and synthesizer. The desktop microphone still uses single-turn workers. Large semantic searches optionally use NumPy to filter batches before scalar scoring. See [ADR 025](docs/decisions/ADR-025.md).

## Phase 22 voice recovery

The main heading follows the host's opening, wake, listening and transcription
stages. Opening shows Preparing until capture is ready. The footer keeps a
short device status so the wake instruction fits even at the minimum width.
The view hides voice instructions when the host is disconnected or stopped.

On a listen request the worker imports the optional Whisper runtime before
starting the thread that waits for cancellation on stdin. A cold NumPy
import stalled with that read pending on Windows. The worker still checks
the model digest under cancellation before capture. The desktop watchdog
covers the entire startup. Playback skips the import.

The local microphone reader uses a higher volume threshold for starting
speech than for continuing an established phrase. This retains quiet syllables
without counting them toward the three loud buffers required to start.
The recognizer still applies the existing wake and transcription confidence checks.

Each voice request owns a Windows job. The desktop reads events on a separate thread so it can enforce stage deadlines even if the worker stops writing. Only a successful exit can publish the pending result. The next Talk request starts a new worker and resolves the default input again. See [ADR 024](docs/decisions/ADR-024.md).

## Phase 21 continuous integration

The Windows verification job installs locked dependencies on an ephemeral runner and calls the same PowerShell checks used locally. The test-only NSIS builder shares payload preparation and manifest generation with the release builder. It uses separate output and never requests a certificate. The [signed release lifecycle](docs/phases/phase-20.md) remains an operator-run check. See [ADR 023](docs/decisions/ADR-023.md).

## Phase 20 release integration

The installed application uses the same voice and task workers as the checkout. The embedded interpreter imports the locked voice wheels before signing. Model files live under the resolved user home, outside the program manifest and data backups. The voice worker checks the pinned digest before loading the model. Missing or damaged files select Windows speech. See [ADR 022](docs/decisions/ADR-022.md).

## Phase 17 approved application control

The [assistant](docs/phases/phase-17.md) can drive applications the operator registered at a terminal. The Rust host starts one private worker per task. Local Qwen turns the request into a plan of typed steps that is checked against the registry, and the host puts one step at a time under single-use, 30-second review. The worker resolves each step's target in a window it opened itself, outlines it, and resolves it again before dispatch through a per-task native UI Automation host. Office programs are navigation only. [ADR 019](docs/decisions/ADR-019.md) records the trust boundary.

## Phase 18 interface redesign

The [assistant view](docs/phases/phase-18.md) adds a design system, four bundled typefaces, a lazily loaded Three.js core and a Motion startup sequence. The core's state is derived from the existing host snapshots by one pure state machine, so a lost host is never shown as working. Performance mode is the default and rendering stops when the panel is hidden or covered. No host command, permission or CSP source is added. [ADR 020](docs/decisions/ADR-020.md) records the choices.

## Phase 09 visual overlays

The [guide](docs/phases/phase-09.md) highlights unique native controls from one approved locate in a click-through overlay with a drawn agent pointer. It follows live control geometry and ends on hotkey, timeout, focus loss or revocation. The desktop assistant adds an in-panel quick guide. [ADR 011](docs/decisions/ADR-011.md) records the overlay boundaries.

## Phase 10 real-time engine

The [engine](docs/phases/phase-10.md) coordinates screen, audio, reasoning and action streams in one asyncio loop. Queues are bounded and freshness-checked, results inherit their input's age, and an interruption epoch drops queued work, pending proposals and workers together. [ADR 012](docs/decisions/ADR-012.md) records the measurements approach.

## Planned boundaries and flow

The [roadmap](docs/ROADMAP.md) separates observation (02), authorized control (03) and visual interpretation (04). The supervised agent (05) dispatches actions through the policy gate. The diagram shows the target design. The current picker cannot execute actions.

```mermaid
flowchart TD
  Voice[Wake detector and transcription] --> Session
  Desktop[Desktop client] --> Session
  Schedule[Opt-in scheduler] --> Session
  Session --> Planner
  Planner <--> Model[Local inference adapter]
  Planner <--> Memory[Scoped retrieval]
  Planner --> Gate[Policy and approval]
  Gate <--> Desktop
  Gate --> Tools[Bounded tool executor]
  Tools --> Windows
  Tools --> Browser
  Tools --> Vision
  Tools --> MCP
  Tools --> Audit[Redacted audit trail]
  Tools --> Session
  Session --> Speech[Speech synthesis]
```

- **Sessions and inference.** Use authenticated loopback JSON for commands and a cancellable event stream for progress. Keep provider-specific model calls behind a local adapter with timeouts, bounded context and explicit unavailable errors. No silent cloud fallback. Benchmark before choosing an engine.
- **Voice.** Pressing Talk starts a bounded capture with an optional local wake filter. Transcribe locally, route text through the session and synthesize replies locally. Support mute, interruption and a visible microphone indicator. Discard raw audio by default.
- **Windows and vision.** Prefer typed OS operations and accessible controls. Resolve approved targets, check identity immediately before acting and verify results. Restrict capture to consented windows or regions, discard frames and treat recognized text as untrusted.
- **Browser.** Isolate an automation profile, constrain origins and downloads, and recheck redirects. Page text cannot grant permissions. Confirm submissions and external side effects.
- **Real-time coordination (Phase 10).** Timestamp observations, bound queues and discard stale screen and audio inputs. Propagate cancellation through reasoning and action dispatch. Revalidate targets after interruptions.
- **Memory (Phase 11).** Separate ephemeral conversation from opt-in durable facts. Store provenance, owner and retention metadata. Start with local structured storage and add semantic indexes only after retrieval evaluation. Scope reads before ranking. Delete derived records with their source. Phase 11 ships SQLite records with FTS5 and a vector index from a digest-pinned local embedding model, fused by rank after a retrieval evaluation. Full-text search remains available without the model. See [ADR 013](docs/decisions/ADR-013.md).
- **Orchestration.** Validate proposed steps against registered schemas. Apply time, retry and step budgets. Check cancellation before each dispatch. Verify outcomes before retrying side effects. Route coding assistance through scoped workspace tools. Connect approved MCP servers through the same policy gate with explicit data scopes. Phase 12 binds each file change and connector call to a hash digest rechecked before dispatch, keeps backups for undo and sends workspace content only to tools approved for it. See [ADR 014](docs/decisions/ADR-014.md).
- **Proactive automation (Phase 13).** Run only approved jobs without side effects, from an operator-started runner with an instance lock. Bind each job to a grant digest rechecked before every run. Claim occurrences before dispatch with a unique key so they run at most once across restarts. Respect pause, quiet hours, cancellation and revocation before and after the claim. See [ADR 015](docs/decisions/ADR-015.md).
- **Performance and security (Phase 14).** Latch one shared emergency stop for every process through a file that each process watches and that survives restarts until the operator clears it. Measure agreed budgets with one script. Store 512-value memory vectors. Audit log calls, process environments and stop coverage statically. See [ADR 016](docs/decisions/ADR-016.md).
- **Security.** Authenticate clients before adding private routes. Deny unknown tools and paths, constrain resolved paths including links, and keep credentials in OS-protected storage. Require approval bound to exact target and arguments for sensitive operations. Expire approvals on change. An independent stop control must prevent new dispatch and cancel workers. Audit decisions and outcomes without payloads. Never expose unrestricted shell execution.
- **Desktop and background.** Use React and TypeScript in a Tauri 2 shell in Phase 08. Add dismissible overlays and a distinct agent cursor in Phase 09. Keep presentation separate from session state. Show activity, permission prompts and stop controls. Use a single per-user background instance with opt-in startup, bounded scheduled work, quiet hours and explicit exit. No privileged service by default.
- **Distribution (Phase 15).** Ship a signed per-user NSIS installer with the embeddable Python runtime and locked packages. Keep data in the per-user folder, apart from program files. Verify program files against a hashed manifest. Record a data format, back up data before any release change and refuse newer formats. Roll back by reinstalling the earlier installer and, when needed, restoring a backup while the shared stop is latched. Keep data on uninstall unless the user chooses otherwise. Keep model downloads out of setup. See [ADR 017](docs/decisions/ADR-017.md).

## Capacity and limits

The discovery machine has a Core Ultra 5 115U, about 15.6 GiB usable RAM and Intel Graphics. Only 4.6 GiB was free at inspection. Treat GPU acceleration as unverified. Start with small quantized CPU models and short context. Measure first token latency, throughput, peak working set and responsiveness under concurrent audio load before scaling. Bound queues and serialize expensive inference initially. Isolate blocking workloads in cancellable workers as needed.

Any local process can read both public endpoints. The private endpoint requires a session bearer token. There are no user accounts, persistent conversations, background supervisor or execution engine. See [ADR 001](docs/decisions/ADR-001.md) and the [phase gates](docs/ROADMAP.md).
